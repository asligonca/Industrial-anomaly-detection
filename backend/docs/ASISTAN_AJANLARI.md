# Asistan ve olay analizi ajanları (Sprint 4 — Emre)

Bu doküman `answer_query` ve `analyze_event` işinde neyin yapıldığını, nasıl çalıştığını, nasıl
denendiğini ve devamında nasıl ilerlenebileceğini anlatır. Uçların kendisi (Berkay) bu işte
değişmedi; yalnızca `app/agents/assistant.py` içindeki iki fonksiyon dolduruldu ve etrafına
yardımcı modüller eklendi.

## 1. Kısa özet

- `POST /api/assistant/query` için `answer_query(db, user, query)`:
  `{"answer": str, "actions": [{"type": "acknowledge_alarm", "event_id": n}]}` döner.
- `GET /api/events/{id}/analysis` için `analyze_event(db, event)`:
  `{"steps": [watcher, regulation, coordinator], "total_ms": int}` döner.
- Model sağlayıcıları: önce Gemini, sonra (anahtar varsa) Groq, sonra Gemini yedek modelleri.
  Gemini ücretsiz katmanı geliştirme sırasında sık `503`/`504` verdiği için Groq yedek olarak
  eklendi.
- Mevzuat metinleri `app/agents/regulations/` altında kısa özet dosyalarıdır ve prompt'a girer.
- Testler gerçek API çağrısı yapmaz; hepsi sahte istemciyle çalışır.

## 2. Uçların sözleşmesi (değişmedi)

| Uç | Başarı | Hatalar |
|---|---|---|
| `POST /api/assistant/query` | `{answer, actions}` | 429 (hız sınırı), 503 (kullanılamıyor), 504 (süre aşımı) |
| `GET /api/events/{id}/analysis` | `{event_id, steps, total_ms}` | 404, 503, 504 |
| `GET /api/agents/status` | ajan durumları | — |

Fonksiyonların kuralları (Berkay'ın görev mesajından):

- Araçlar yalnızca `run_tool(db, ad, argümanlar)` ile çağrılır; declaration'lar `TOOLS`
  şemalarından üretilir.
- `actions` yalnızca `acknowledge_alarm` aracının döndürdüğü `action`'dan gelir; model metninden
  elle üretilmez. Araç `error` döndürdüyse öneri eklenmez.
- Fonksiyonlar veritabanına yazmaz (`agent_logs` ve `event_analyses` kayıtlarını uçlar yazar).
- LLM'e görüntü değil yalnızca metaveri gider.
- Anahtar yok, API hatası, kota, kullanılamayan yanıt → `AssistantUnavailable` (503).
  Süre aşımı → `TimeoutError` (504).
- `settings.assistant_timeout_seconds` süresi istemciye de verilir.
- Fonksiyonlar ayrı thread'de, kendi db oturumlarıyla çağrılır.

## 3. Dosyalar

| Dosya | Görev |
|---|---|
| `app/agents/assistant.py` | İki fonksiyon ve yardımcıları (`_ask`, `_step`, `plain_text`, Gözcü metni, sorgu hazırlama) |
| `app/agents/llm.py` | Sağlayıcı zinciri, ortak süre bütçesi (`Deadline`), sağlayıcı bekletme (cooldown), `ask()` |
| `app/agents/gemini.py` | google-genai ile function calling, araç döngüsü, hata eşleme |
| `app/agents/groq.py` | Groq (OpenAI uyumlu) yedek istemci, `httpx` ile; araç döngüsü, şema sadeleştirme |
| `app/agents/prompts.py` | Türkçe sistem talimatları (asistan, mevzuat, koordinatör) ve etiketler |
| `app/agents/regulation.py` | `regulations/*.md` okuma; olay türüne göre ve mevzuat sorusu için tümü |
| `app/agents/regulations/genel.md`, `kkd.md`, `yasakli_bolge.md` | Mevzuat özetleri (madde numaralı) |
| `tests/test_llm_agents.py` | Bu işin testleri (53 test) |

Berkay'ın dosyalarında yapılan küçük eklemeler:

- `app/core/config.py`: yeni ayarlar (aşağıda). Mevcut alanlar değişmedi.
- `requirements.txt`: `google-genai==3.6.1`.
- `tests/conftest.py`: `no_gemini_key` fixture'ı `settings.groq_api_key`'i de boşaltır.
- `.env.example`: yeni değişkenler açıklandı.

## 4. Ayarlar (`.env`)

| Değişken | Varsayılan | Açıklama |
|---|---|---|
| `GEMINI_API_KEY` | boş | Gemini anahtarı (yalnızca backend `.env`) |
| `GEMINI_MODEL` | `gemini-3.8-flash` | Ana model |
| `GEMINI_FALLBACK_MODELS` | `gemini-3.7-flash,gemini-3.5-flash` | Yedek Gemini modelleri |
| `GEMINI_THINKING_LEVEL` | `low` | Düşünme seviyesi (hız için düşük) |
| `GROQ_API_KEY` | boş | Groq anahtarı; boşsa Groq zincire girmez |
| `GROQ_MODEL` | `openai/gpt-oss-120b` | Groq modeli (`llama-3.3-70b-versatile` kullanımdan kalkıyor) |
| `ASSISTANT_TIMEOUT_SECONDS` | `20` | Toplam süre bütçesi (Berkay'ın ayarı) |
| `ASSISTANT_REQUEST_TIMEOUT_SECONDS` | `10` | Tek bir model isteğinin en fazla süresi |
| `ASSISTANT_PROVIDER_COOLDOWN_SECONDS` | `60` | Başarısız sağlayıcıyı bekletme süresi |
| `ASSISTANT_MAX_TOOL_ROUNDS` | `5` | Araç çağırma turu üst sınırı |
| `ASSISTANT_RATE_LIMIT_PER_MINUTE` | `10` | Kullanıcı başına dakikalık sınır (Berkay'ın ayarı) |

Anahtarlar yalnızca backend `.env` dosyasında durur; repoya, sohbete ya da ekran görüntüsüne
girmemelidir. Demo bilgisayarında kendi anahtarlar kullanılır.

## 5. Nasıl çalışıyor

### 5.1 Sağlayıcı zinciri ve süre bütçesi (`llm.py`)

1. Bir çağrı başında `new_deadline()` ile toplam bütçe belirlenir: `0.95 × assistant_timeout_seconds`.
   Bu bütçe araç döngüsünün ve yedek denemelerin toplamıdır.
2. Her model isteğinin süresi `min(kalan süre, assistant_request_timeout_seconds)` olur ve
   istemciye iletilir. Kalan süre 0,5 sn'nin altına inerse `LLMTimeout` atılır.
3. Sıra: ana Gemini modeli → Groq (anahtar varsa) → Gemini yedek modelleri.
4. Bir sağlayıcı/model hata verirse (`LLMError`/`LLMTimeout`) `assistant_provider_cooldown_seconds`
   boyunca beklemeye alınır ve sıradakine geçilir. Bu, bozuk bir modelin her adımda bütçeyi
   tüketmesini önler. Hepsi bekletmedeyse tam liste yine denenir. Başarıda bekletme temizlenir.
5. Hepsi başarısız olursa: süre bittiyse `TimeoutError` (504), değilse `AssistantUnavailable` (503).

### 5.2 Araç döngüsü (`gemini.py`, `groq.py`)

- Araç tanımları `TOOLS` şemalarından üretilir. Gemini için otomatik fonksiyon çağırma kapalıdır;
  döngü elle yürütülür: model araç ister → `run_tool` çalışır → sonuç modele verilir.
- `assistant_max_tool_rounds` turdan sonra model araçsız (`FunctionCallingConfigMode.NONE`) son
  cevabı yazmaya zorlanır.
- `acknowledge_alarm` sonucundaki `action`, `actions` listesine girer.
- Groq tarafında şemalardaki `$defs`/`anyOf` gibi kısımlar `clean_schema` ile sadeleştirilir.
- Hata gövdesi ve anahtar hiçbir zaman loglanmaz.

### 5.3 `answer_query`

1. `llm.new_deadline()`.
2. Soruda mevzuat anahtar kelimesi varsa (`mevzuat`, `yönetmelik`, `kanun`, `madde`, `6331`,
   `ceza`, `yasa`, `hüküm`, `kkd`) üç mevzuat özeti sistem talimatına eklenir. Diğer sorularda
   eklenmez (token ve hız için; Groq ücretsiz katmanında dakikalık token sınırı düşüktür).
3. Model araçlarla çalışır (`get_events`, `get_event_summary`, `get_camera_status`,
   `acknowledge_alarm`).
4. Model cevabındaki Markdown işaretleri (`**`, `__`, `` ` ``, `#` başlıklar) `plain_text` ile
   silinir; arayüz düz metin gösterir ve sesli okuma "yıldız yıldız" demez.
5. Boş cevap `NO_ANSWER_TEXT` olur.

### 5.4 `analyze_event`

1. Anahtar yoksa `AssistantUnavailable`.
2. `get_event_summary` ile olay özeti alınır.
3. **Gözcü** adımı: LLM'siz, özet verisinden üretilen deterministik metin.
4. **Mevzuat** adımı: olay türüne göre `regulation.load(type)` metni + özet → araçsız LLM çağrısı.
5. **Koordinatör** adımı: olay + Gözcü + Mevzuat çıktısı → araçsız LLM çağrısı (2–3 cümle karar
   özeti). Güven %70'in altındaysa önce doğrulama önerir.
6. Boş metin `AssistantUnavailable` olur; dönüşte `total_ms` süredir.

### 5.5 Mevzuat metinleri

`regulations/*.md` resmî metnin kısa özetidir, kendisi değildir (dosyaların başında yazar).
Madde numaraları resmî kaynaklardan (csgb.gov.tr, mevzuat metinleri) kontrol edilerek yazıldı;
kaynakta olmayan açıklama eklenmedi. Olay türü → dosya eşlemesi `regulation.TYPE_FILES`:

- `no_helmet`, `no_vest` → `genel.md` + `kkd.md`
- `restricted_zone` → `genel.md` + `yasakli_bolge.md`

Mevzuat talimatlarının önemli kuralları: yalnızca verilen metne dayan; madde numarasını yalnızca
metinde o numarayla yazılı hükme bağla ve kanun/yönetmelik adını başlığa göre söyle; Ek-2 ve Ek-3
gibi ekleri karıştırma; metinde yazmayan neden/amaç/sonuç ekleme; bir yükümlülüğü metindeki
kişiye ait söyle; "yasal ihlaldir", "ceza gerektirir" gibi hukuki sonuç çıkarma.

## 6. Testler

- `tests/test_llm_agents.py` (53 test): sahte Gemini (`FakeGemini`) ve Groq `httpx.post`
  taklidi; araç döngüsü, `actions` kuralı, hata eşleme (503/504), yedek sağlayıcılar, süre
  bütçesi, bekletme, analiz adımları, mevzuat yükleme ve mevzuat sorusu, `plain_text`,
  Berkay'ın uçlarından uçtan uca.
- Testlerde anahtarlar boşaltılır (`conftest.py`); anahtar boşken fonksiyonlar
  `AssistantUnavailable` atar.
- Tüm takım: 337 test geçti (yerel çalıştırma).

Çalıştırma (backend klasöründe, venv aktifken):

```powershell
python -m pytest tests -q
```

## 7. Yerelde deneme (Windows, PowerShell)

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
alembic upgrade head
uvicorn app.main:app --port 8000
```

`.env` içinde en az bir anahtar olmalı (`GEMINI_API_KEY` ve/veya `GROQ_API_KEY`).
Swagger'da giriş: `/docs` → Authorize (`operator` / `operator1234` seed kullanıcısı).

- `POST /api/assistant/query` ile `{"query": "Son bir saatte kaç ihlal oldu?"}`
- `POST /api/assistant/query` ile `{"query": "Baret mevzuatı nedir?"}`
- `GET /api/events/{id}/analysis`
- `GET /api/agents/status` (`decisions_today` bugünkü kayıtlı analiz sayısıdır)

Arayüz: `frontend/.env` içinde `VITE_USE_MOCK=false`, `npm install`, `npm run dev`,
tarayıcıda `http://localhost:5173` (backend CORS yalnızca bu adrese izin verir).

## 8. Bilinen noktalar

- **Gerçek Gemini function calling doğrulanmadı.** Geliştirme anahtarında Gemini çoğu çağrıda
  `503`/`504` verdi; cevaplar Groq ile üretildi. Gemini araç şemaları (`$defs`/`anyOf`) gerçek
  çağrıyla bir kez denenmelidir.
- `GET /api/agents/status` Mevzuat/Koordinatör için yalnızca `GEMINI_API_KEY`'e bakıyor; yalnızca
  Groq anahtarıyla çalışan kurulumda `down` gösterir. Bu işte fonksiyonlar anahtarlardan en az
  biri varsa çalışır (anahtarların ikisi de boşsa 503).
- `rules` hâlâ `null`; mevzuat dosya sayısıyla doldurulabilir.
- Mevzuat derlemesi şimdilik 3 kısa özet dosyası. Hedef 20–30 madde ise genişletilmeli; her madde
  resmî metinden doğrulanarak eklenmeli. pgvector gelirse `search_regulations` bunun yerini alır.
- Mevzuat sorusu tespiti anahtar kelimeyle yapılır (kaba): alakasız bir soruda "madde" geçerse
  mevzuat metni gereksiz eklenir (yalnızca daha fazla token).
- Başarısız sağlayıcı bekletmesi süreç içi (bellek) bir sözlüktür; çok süreçli çalışmada her süreç
  kendini yönetir.
- Groq ücretsiz katmanı düşük sınırlıdır (modele bağlı dakikalık istek/token). Demo için kendi
  anahtar ve modeliyle denenmeli.
- Ses: sesli okuma frontend'de (Piper, tarayıcı yedeği); backend'de TTS ucu yok.

## 9. Devamında nasıl ilerlenir (öneri)

1. PR incelemesi ve merge (Berkay), ardından `docs/SPRINT_PLAN.md` satır 138'in işaretlenmesi.
2. Gerçek Gemini ile araç çağrısını (function calling) bir kez uçtan uca denemek ve
   `GEMINI_MODEL` seçimini netleştirmek.
3. Mevzuat derlemesini genişletmek (20–30 madde) ya da pgvector + `search_regulations` kararı.
4. `agents/status` içinde `rules` sayısı ve Groq-yalnız kurulum durumu.
5. Demo bilgisayarında kendi anahtarlarla, gerçek eğitilmiş model ve verilerle prova
   (Sprint 5: uçtan uca demo provası).
6. İstenirse backend TTS ucu (`POST /api/tts`) ayrı bir iş olarak planlanabilir.
