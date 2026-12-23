# Asistan ve olay analizi ajanları (Emre)

Bu doküman asistanın (`answer_query`) ve olay analizinin (`analyze_event`) nasıl çalıştığını,
hangi ayarlarla yönetildiğini, nasıl denendiğini ve bilinen sınırlarını anlatır. Uçlar
(`app/services/assistant.py`, `app/api/routes/`) Berkay'ındır; burada anlatılan, `app/agents/`
altındaki ajan kodudur.

Geçmiş: #45 (asistan ve analiz, Gemini + Groq), #52 (zaman aşımı, beklenmeyen yanıtlar,
`agents/status`, prompt kuralları), #58 (OpenAI uyumlu sağlayıcı, ayarlanabilir sağlayıcı sırası).

## 1. Kısa özet

- `POST /api/assistant/query` → `answer_query(db, user, query)`:
  `{"answer": str, "actions": [{"type": "acknowledge_alarm", "event_id": n}]}`.
- `GET /api/events/{id}/analysis` → `analyze_event(db, event)`:
  `{"steps": [watcher, regulation, coordinator], "total_ms": int}`.
- Model sağlayıcıları: Gemini, Groq ve OpenAI uyumlu herhangi bir servis. Sıra
  `LLM_PROVIDER_ORDER` ile belirlenir (varsayılan `gemini,groq,openai`); anahtarı olmayan atlanır.
  Biri yoğunluk, zaman aşımı ya da hata verirse sıradaki denenir.
- LLM'e görüntü gitmez, yalnızca metaveri gider (bkz. bölüm 7).
- Mevzuat, `app/agents/regulations/` altındaki kısa özet dosyalarından prompt'a girer.
  pgvector ile mevzuat arama (RAG) sonraki çalışmalardadır.
- Testler gerçek API çağrısı yapmaz; hepsi sahte istemciyle çalışır.

## 2. Uçların sözleşmesi

| Uç | Başarı | Hatalar |
|---|---|---|
| `POST /api/assistant/query` | `{answer, actions}` | 429 (hız sınırı), 503 (kullanılamıyor), 504 (süre aşımı) |
| `GET /api/events/{id}/analysis` | `{event_id, steps, total_ms}` | 404, 503, 504 |
| `GET /api/agents/status` | ajan durumları | — |

Kurallar:

- Araçlar yalnızca `run_tool(db, ad, argümanlar)` ile çağrılır; araç tanımları `TOOLS`
  şemalarından üretilir.
- `actions` yalnızca `acknowledge_alarm` aracının döndürdüğü `action`'dan gelir; model metninden
  üretilmez. Asistan hiçbir olayın durumunu değiştirmez: öneri ön yüzde onay kartı olarak çıkar,
  operatör onaylarsa ön yüz `PATCH /api/events/{id}/status` çağırır.
- Ajan kodu veritabanına yazmaz (`agent_logs` ve `event_analyses` kayıtlarını uçlar yazar).
- Anahtar yok, API hatası, kota, kullanılamayan yanıt → `AssistantUnavailable` (503).
  Süre aşımı → `TimeoutError` (504). İstemciye hata metni gitmez.
- Fonksiyonlar ayrı thread'de, kendi db oturumlarıyla çağrılır.

## 3. Dosyalar

| Dosya | Görev |
|---|---|
| `app/agents/assistant.py` | İki fonksiyon ve yardımcıları (`_ask`, `_step`, `plain_text`, Gözcü metni, sorgu hazırlama) |
| `app/agents/llm.py` | Sağlayıcı sırası, ortak süre bütçesi (`Deadline`), sağlayıcı bekletme (cooldown), `ask()` |
| `app/agents/gemini.py` | google-genai ile function calling ve araç döngüsü |
| `app/agents/openai_compat.py` | OpenAI uyumlu Chat Completions için ortak araç döngüsü (`Endpoint`) |
| `app/agents/groq.py` | Groq: `openai_compat` üzerine adres + anahtar |
| `app/agents/openai.py` | OpenAI ya da uyumlu servis (`OPENAI_BASE_URL`): `openai_compat` üzerine adres + anahtar |
| `app/agents/tools.py` | Araçlar: `get_events`, `get_event_summary`, `get_camera_status`, `acknowledge_alarm` (Berkay) |
| `app/agents/prompts.py` | Türkçe sistem talimatları (asistan, mevzuat, koordinatör) ve etiketler |
| `app/agents/regulation.py` | `regulations/*.md` okuma; olay türüne göre ve mevzuat sorusu için tümü |
| `app/agents/regulations/` | `genel.md` (6331), `kkd.md` (KKD Yönetmeliği), `yasakli_bolge.md` |
| `tests/test_llm_agents.py` | Ajan testleri |

## 4. Ayarlar (`.env`)

| Değişken | Varsayılan | Açıklama |
|---|---|---|
| `GEMINI_API_KEY` | boş | Gemini anahtarı |
| `GEMINI_MODEL` | `gemini-3.5-flash` | Gemini modeli. `gemini-3.8-flash` araçlı yanıtta ~28 sn sürüp 20 sn sınırını aşıyor. |
| `GEMINI_FALLBACK_MODELS` | boş | İsteğe bağlı yedek Gemini modelleri; her zaman en sonda denenir |
| `GEMINI_THINKING_LEVEL` | `low` | Düşünme seviyesi (hız için düşük) |
| `GROQ_API_KEY` | boş | Groq anahtarı; boşsa Groq atlanır |
| `GROQ_MODEL` | `openai/gpt-oss-120b` | Groq modeli |
| `OPENAI_API_KEY` | boş | OpenAI ya da uyumlu servisin anahtarı; boşsa atlanır |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | OpenRouter, Ollama, LM Studio, DeepSeek… için yalnızca bu değişir |
| `OPENAI_MODEL` | `gpt-4o-mini` | Araç çağırmayı (function calling) desteklemeli |
| `LLM_PROVIDER_ORDER` | `gemini,groq,openai` | Deneme sırası. Anahtarı olmayan atlanır; listede olmayan bilinen sağlayıcı sona eklenir |
| `ASSISTANT_TIMEOUT_SECONDS` | `20` | Toplam süre; dolunca 504 |
| `ASSISTANT_REQUEST_TIMEOUT_SECONDS` | `10` | Tek bir model isteğinin en fazla süresi |
| `ASSISTANT_PROVIDER_COOLDOWN_SECONDS` | `60` | Hata veren sağlayıcı/modeli bekletme süresi |
| `ASSISTANT_MAX_TOOL_ROUNDS` | `5` | Bir soruda en fazla araç turu |
| `ASSISTANT_RATE_LIMIT_PER_MINUTE` | `10` | Kullanıcı başına dakikalık soru sınırı |

Anahtarlardan en az biri dolu olmalıdır; hepsi boşsa asistan ve analiz 503 döner, Mevzuat ve
Koordinatör ajanları `down` görünür. Anahtarlar yalnızca backend `.env` dosyasında durur; repoya,
sohbete ya da ekran görüntüsüne girmez ve loglarda maskelenir. Demo bilgisayarında kendi
anahtarlar kullanılır.

Demo için önerilen: Gemini, Groq ve OpenAI anahtarlarının üçü de dolu. Gemini yoğun saatlerde sık
503/504 verdiği için `LLM_PROVIDER_ORDER=openai,gemini,groq` daha kararlıdır.

## 5. Nasıl çalışıyor

### 5.1 Sağlayıcı zinciri ve süre bütçesi (`llm.py`)

1. Çağrı başında toplam bütçe belirlenir: `0.95 × ASSISTANT_TIMEOUT_SECONDS`. Bu bütçe araç
   döngüsünün ve yedek denemelerin toplamıdır.
2. Her model isteğinin süresi `min(kalan süre, ASSISTANT_REQUEST_TIMEOUT_SECONDS)` olur.
   Kalan süre 3 sn'nin altındaysa yeni deneme başlatılmaz, 504 döner.
3. Sıra `LLM_PROVIDER_ORDER`'a göre, anahtarı olanlarla kurulur; yedek Gemini modelleri en sonda.
4. Hata veren (sağlayıcı, model) `ASSISTANT_PROVIDER_COOLDOWN_SECONDS` boyunca atlanır; hepsi
   bekletmedeyse tam liste yine denenir. Başarıda bekletme kalkar.
5. Hepsi başarısız olursa: süre bittiyse `TimeoutError` (504), değilse `AssistantUnavailable` (503).

### 5.2 Araç döngüsü (`gemini.py`, `openai_compat.py`)

- Model araç ister → `run_tool` çalışır → sonuç modele verilir. `ASSISTANT_MAX_TOOL_ROUNDS`
  turdan sonra model araçsız son cevabı yazmaya zorlanır.
- `acknowledge_alarm` sonucundaki `action`, `actions` listesine girer.
- OpenAI uyumlu tarafta şemalardaki `$defs`/`anyOf` gibi kısımlar `clean_schema` ile sadeleştirilir.
- Beklenmeyen yanıtlar (aday yok, içerik filtresi, bozuk JSON) `LLMError`'a çevrilir ve sıradaki
  sağlayıcı denenir. Loga yalnızca model adı, durum kodu ve hata türü yazılır; hata gövdesi ve
  anahtar yazılmaz.

### 5.3 `answer_query`

1. Soruda mevzuat anahtar kelimesi varsa (`mevzuat`, `yönetmeli`, `kanun`, `madde`, `6331`,
   `ceza`, `yasal`, `hüküm`, `kkd`, `aykırı`, `zorunlu`, `yükümlü`, `isg`, `iş sağlığı`,
   `koruyucu donanım`) üç mevzuat özeti sistem talimatına eklenir (~5 bin karakter). Diğer
   sorularda eklenmez.
2. Model araçlarla çalışır.
3. Markdown işaretleri `plain_text` ile silinir; arayüz düz metin gösterir, sesli okuma
   "yıldız yıldız" demez. Boş cevap `NO_ANSWER_TEXT` olur.

### 5.4 `analyze_event` (çoklu ajan hattı)

1. **Gözcü**: LLM'siz; olay verisinden (tür, kamera, alan, zaman, güven, ciddiyet, bölge) üretilen
   gözlem metni.
2. **İSG Mevzuat**: olay türüne göre mevzuat özeti + olay bilgisi → araçsız LLM çağrısı (2–4 cümle,
   hangi hükümlerle ilgili olabileceği).
3. **Koordinatör**: olay + Gözcü + Mevzuat çıktısı → araçsız LLM çağrısı (2–3 cümle karar özeti
   ve sonraki adım önerisi). Güven %70'in altındaysa önce doğrulama önerir; hukuki ya da kesin
   hüküm kurmaz, ciddiyeti olaydaki alandan aktarır.
4. Boş adım metni 503 olur. Sonuç olay başına bir kez kaydedilir.

### 5.5 Mevzuat metinleri

`regulations/*.md` resmî metnin kısa özetidir, kendisi değildir (dosyaların başında yazar).
Olay türü → dosya eşlemesi (`regulation.TYPE_FILES`):

- `no_helmet`, `no_vest` → `genel.md` + `kkd.md` (baret: Ek-2 baş koruyucular; yelek: Ek-2 gövde
  koruyucuları içindeki yansıtıcı/floresan giysiler, Ek-3 görünürlük gerektiren işler)
- `restricted_zone` → `genel.md` + `yasakli_bolge.md`

Talimat kuralları: yalnızca verilen metne dayan; madde numarasını yalnızca metinde o numarayla
yazılı hükme bağla; Ek-2 ve Ek-3'ü karıştırma; metinde olmayan neden/sonuç ekleme; işverenin
görevini çalışana yükleme; "aykırıdır", "yasal ihlaldir", "ceza gerektirir" deme.

## 6. Testler

- `tests/test_llm_agents.py`: sahte Gemini ve `httpx.post` taklidi; araç döngüsü, `actions`
  kuralı, hata eşleme (503/504), sağlayıcı sırası ve yedekler (Gemini → Groq/OpenAI), süre bütçesi,
  bekletme, bozuk yanıtlar, analiz adımları, mevzuat yükleme ve mevzuat sorusu tespiti, `plain_text`.
- `tests/conftest.py` testlerde tüm anahtarları boşaltır ve sırayı varsayılana çeker; geliştiricinin
  `.env`'i testlerden gerçek istek attırmaz.

```powershell
python -m pytest tests -q
```

## 7. LLM'e ne gider (gizlilik)

Görüntü ve dosya yolu gitmez. Giden metaveri: olay kodu, türü, ciddiyeti, güven değeri, durumu,
zamanı; kamera adı, alanı, konumu; bölge adı; durum geçmişi (durum, kullanıcı adı, operatörün
yazdığı not); asistan sorusunun metni. Bunlar `LLM_PROVIDER_ORDER`'daki ilk yanıt veren sağlayıcıya
(Gemini, Groq ya da OpenAI) gider.

## 8. Yerelde deneme (Windows, PowerShell)

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
alembic upgrade head
python -m app.scripts.seed      # yalnızca boş veritabanında, demo kullanıcılar ve örnek olaylar
uvicorn app.main:app --port 8000
```

Swagger: `/docs` → Authorize (`operator` / `operator1234`).

- `POST /api/assistant/query`: "Son bir saatte kaç ihlal oldu?", "Hangi kameralar aktif?",
  "Baret mevzuatı nedir?"
- `GET /api/events/{id}/analysis` (bir `no_vest` olayında Mevzuat adımı yansıtıcı giysiye dayanmalı)
- `GET /api/agents/status`: Koordinatör `model` alanı yapılandırılmış sırayı gösterir, ör.
  `gemini-3.5-flash (yedek: groq/openai/gpt-oss-120b)`.

PowerShell 5'te Türkçe karakterli gövde bozulabilir (`There was an error parsing the body`);
gövdeyi UTF-8 bayt olarak gönderin ya da Swagger'ı kullanın.

## 9. Bilinen noktalar

- **Gemini kararlılığı:** ücretsiz katmanda `gemini-3.5-flash` sık 503/504 verdi; cevaplar çoğu
  zaman yedek sağlayıcıdan geldi. Demoda OpenAI'yı önce koymak daha güvenli.
- **Groq kotası:** ücretsiz katmanda art arda birkaç soru dakikalık sınırı doldurup 429 verebilir.
  Gemini de yanıt vermiyorsa soru 503/504 olur. Demoda sorular arasında kısa ara verin.
- **"Çevrimiçi" sorusu:** `get_camera_status` kameranın ayarda aktif olup olmadığını (`is_active`)
  bilir, canlı akışın ya da dedektörün çalıştığını bilmez. Asistan talimatı bunu söylemesini ister.
- **Hangi sağlayıcının cevap verdiği** yanıtta ya da `agents/status`'ta görünmez; yalnızca backend
  logunda hata veren sağlayıcılar yazar.
- `OPENAI_MODEL` başka bir modele çevrilirse istek `temperature: 0.2` gönderdiği için bunu kabul
  etmeyen modellerde 400 alınabilir.
- Mevzuat sorusu tespiti anahtar kelimeyle yapılır (kaba).
- Sağlayıcı bekletmesi süreç içi bellektedir; çok süreçli çalışmada her süreç kendini yönetir.
- Sesli okuma ön yüzdedir (Piper, tarayıcı yedeği); backend'de TTS ucu yok.

## 10. Sonraki çalışmalar

1. pgvector ile mevzuat arama (RAG) ve `search_regulations` aracı; mevzuat derlemesinin resmî
   metinden doğrulanarak genişletilmesi.
2. Yanıtı hangi sağlayıcının verdiğinin `agent_logs`'a ya da durum ucuna yazılması.
3. `agents/status` içinde `rules` sayısı.
4. Sesli komutlar (sayfa açma, olay üstlenme), ön yüzle birlikte.
