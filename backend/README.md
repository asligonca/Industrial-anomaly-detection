# Backend

Endüstriyel güvenlik sisteminin API'si (FastAPI + SQLAlchemy + SQLite). Kullanıcı girişini, kamera/bölge/olay
kayıtlarını, olay durum geçmişini ve denetim kaydını yönetir.

- **Dedektör** (`detector/`): baretsiz durumları tespit edip olayı `POST /api/internal/events` ile buraya gönderir.
  Backend olayı kaydeder, görüntüsünü saklar ve panele iletir. Kamera akışını da dedektörden alıp panele aktarır.
- **Frontend** (`frontend/`): REST uçlarını (`/api`) ve canlı alarm WebSocket'ini (`/ws/alarms`) kullanır.
- **Model sağlayıcıları** (Gemini, Groq, OpenAI uyumlu): Olay analizi ve asistan soruları için backend'den çağrılır; biri yanıt
  veremezse sıradaki denenir (`LLM_PROVIDER_ORDER`). Anahtarlar yalnızca backend `.env`'inde durur.

## Gereksinimler
- Windows, PowerShell
- Python 3.13
- Veritabanı varsayılan olarak SQLite'tır, ayrı kurulum gerekmez (PostgreSQL için aşağıdaki "PostgreSQL ile çalıştırma" bölümüne bakın)

## Kurulum
Tüm komutlar `backend` klasöründe çalıştırılır.

1. Sanal ortam ve paketler:
```powershell
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

2. Ayar dosyası:
```powershell
copy .env.example .env
```
`.env` dosyasını açıp anahtarları doldurun. Rastgele anahtar üretmek için:
```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```
- `JWT_SECRET_KEY` **zorunludur** (en az 32 karakter). Yukarıdaki komutun çıktısını yazın; yoksa uygulama ve Alembic açılmaz.
- `INTERNAL_API_KEY` dedektör olay gönderecekse gerekir (isteğe bağlı, aynı komut yeterli). Boşsa `/api/internal/*` uçları 503 döner.
- Asistan ve olay analizi için `GEMINI_API_KEY`, `GROQ_API_KEY` ya da `OPENAI_API_KEY`'den en az biri gerekir (isteğe bağlı). Üçü de boşsa bu özellikler kapalıdır.
- Diğerlerini değiştirmeniz gerekmez, bkz. [Ayarlar](#ayarlar).

3. Tabloları oluşturun:
```powershell
alembic upgrade head
```

4. İlk admin kullanıcısını ekleyin (parola iki kez sorulur, en az 8 karakter):
```powershell
python -m app.scripts.create_admin --username admin
```

5. İsteğe bağlı geliştirme verisi: 3 kamera (KKD kontrolleriyle), bölgeler, 50 olay ve demo kullanıcılar
(`admin / admin1234`, `operator / operator1234`). Tekrar çalıştırılınca veriyi çoğaltmaz,
var olan kullanıcıların parolasına dokunmaz. Demo parolaları yalnızca geliştirme içindir.
```powershell
python -m app.scripts.seed
```

6. Sunucuyu başlatın:
```powershell
uvicorn app.main:app --reload
```
API dokümantasyonu: http://127.0.0.1:8000/docs, sağlık kontrolü: http://127.0.0.1:8000/health

## Ayarlar
Ayarlar `.env` dosyasından okunur (`.env.example` şablondur). Zorunlu olan tek ayar `JWT_SECRET_KEY`'dir.

| Değişken | Varsayılan | Ne zaman gerekir |
|---|---|---|
| `JWT_SECRET_KEY` | yok | **Zorunlu.** En az 32 karakter. |
| `APP_NAME` | `Akıllı Güvenlik API` | İsteğe bağlı. Swagger başlığı. |
| `DATABASE_URL` | `sqlite:///./app.db` | İsteğe bağlı. Göreli yol komutun çalıştığı klasöre göre çözülür (`backend`). |
| `JWT_ALGORITHM` | `HS256` | İsteğe bağlı. |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `60` | İsteğe bağlı. Giriş token'ının ömrü. |
| `CORS_ORIGINS` | `["http://localhost:5173"]` | Frontend başka adresten açılıyorsa. JSON listesi olarak yazılır. |
| `INTERNAL_API_KEY` | boş | Dedektör olay gönderecekse. Boşsa `/api/internal/*` 503 döner. |
| `MEDIA_DIR` | `media` | İsteğe bağlı. Olay görüntüleri `<MEDIA_DIR>/snapshots/` altına yazılır. |
| `SNAPSHOT_RETENTION_DAYS` | `30` | İsteğe bağlı. Görüntü saklama süresi (gün), `0` = temizlik kapalı. |
| `DUPLICATE_WINDOW_SECONDS` | `30` | İsteğe bağlı. Aynı kamera + track + türde bu sürede yeni olay açılmaz, `0` = kapalı. |
| `DETECTOR_STREAM_URL` | `http://127.0.0.1:8001` (`.env.example`'da) | Canlı kamera akışı için. Boşsa akış 503 döner. |
| `DETECTOR_STREAM_KEY` | boş | Dedektörün `stream.api_key` değeri. Dedektörde anahtar yoksa boş kalır. |
| `GEMINI_API_KEY` | boş | Asistan ve olay analizi için. `GROQ_API_KEY` ve `OPENAI_API_KEY` de boşsa ikisi de 503 döner. |
| `GEMINI_MODEL` | `gemini-3.5-flash` | İsteğe bağlı. Asistan ve analizin kullandığı Gemini modeli. `gemini-3.8-flash` araçlı yanıtta ~28 sn sürüp 20 sn sınırını aşıyor. |
| `GEMINI_FALLBACK_MODELS` | boş | İsteğe bağlı. Yedek Gemini modelleri (virgülle); `LLM_PROVIDER_ORDER`'daki tüm sağlayıcılardan sonra, en sonda sırayla denenir. |
| `GEMINI_THINKING_LEVEL` | `low` | İsteğe bağlı. `minimal`, `low`, `medium`, `high`; boş = modelin varsayılanı. Düşük seviye daha hızlıdır. |
| `GROQ_API_KEY` | boş | İsteğe bağlı. Groq sağlayıcısı: doluysa varsayılan sırada ana Gemini modelinden sonra denenir, boşsa atlanır. |
| `GROQ_MODEL` | `openai/gpt-oss-120b` | İsteğe bağlı. Groq'ta kullanılan model. |
| `OPENAI_API_KEY` | boş | İsteğe bağlı. OpenAI ya da OpenAI uyumlu bir sağlayıcının anahtarı; boşsa bu sağlayıcı atlanır. |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | OpenAI dışında uyumlu bir sağlayıcı (ör. OpenRouter, Ollama) kullanılacaksa. `/chat/completions` öncesindeki adres. |
| `OPENAI_MODEL` | `gpt-4o-mini` | İsteğe bağlı. Bu sağlayıcının modeli; araç çağırmayı (function calling) desteklemelidir. |
| `LLM_PROVIDER_ORDER` | `gemini,groq,openai` | İsteğe bağlı. Sağlayıcı deneme sırası (virgülle). Anahtarı olmayan atlanır; listede yazılmayan sağlayıcı kapanmaz, sona eklenir. |
| `ASSISTANT_REQUEST_TIMEOUT_SECONDS` | `10` | İsteğe bağlı. Tek bir model isteğinin üst süresi; toplam süre `ASSISTANT_TIMEOUT_SECONDS`'tır. |
| `ASSISTANT_PROVIDER_COOLDOWN_SECONDS` | `60` | İsteğe bağlı. Hata veren model bu süre boyunca atlanır, `0` = kapalı. |
| `ASSISTANT_MAX_TOOL_ROUNDS` | `5` | İsteğe bağlı. Bir soruda modelin en fazla kaç tur araç çağırabileceği. |
| `ASSISTANT_TIMEOUT_SECONDS` | `20` | İsteğe bağlı. Asistan sorusu ya da analiz bu sürede bitmezse 504. Kalan süre 3 sn'nin altına inerse yeni model denenmez, yine 504. |
| `ASSISTANT_RATE_LIMIT_PER_MINUTE` | `10` | İsteğe bağlı. Kullanıcı başına dakikadaki soru sayısı, aşılırsa 429. |

Not: `DETECTOR_STREAM_URL` kodda varsayılan olarak boştur, `.env.example` ise `http://127.0.0.1:8001` ile gelir.
`.env.example`'ı kopyalarsanız dolu olur.

Demo notu: Gemini sık 503 verirse `LLM_PROVIDER_ORDER=openai,gemini,groq` kullanılabilir (`OPENAI_API_KEY` dolu olmalıdır).

## Dedektör ve ön yüzle birlikte çalıştırma
Sıra: backend, dedektör, frontend. Anahtarların eşleşmesi gerekir:

| Backend `.env` | Karşılığı |
|---|---|
| `INTERNAL_API_KEY` | Dedektör `sink.api_key` (dedektör bunu `BARET_API_KEY` ortam değişkeninden okur) |
| `DETECTOR_STREAM_KEY` | Dedektör `stream.api_key` (`BARET_STREAM_KEY`) |
| `DETECTOR_STREAM_URL` | Dedektör `stream.host` ve `stream.port` (varsayılan `127.0.0.1:8001`) |
| `CORS_ORIGINS` | Frontend'in açıldığı adres (varsayılan `http://localhost:5173`) |

- Dedektör `sink.type: http` ve `sink.url: http://127.0.0.1:8000/api/internal/events` olmalıdır.
  Backend `uvicorn` ile 8000 portunda çalışır.
- Dedektör akışı için `stream.enabled: true` yapın. Anahtar kullanmayacaksanız iki tarafta da boş bırakın.
- Frontend'i gerçek backend'e bağlamak için `frontend/.env` içinde `VITE_USE_MOCK=false` ve
  `VITE_API_URL=http://localhost:8000/api` olmalıdır.
- Backend'in dedektör adresinde **`127.0.0.1`** kullanın, `localhost` değil: Windows `localhost`'u önce IPv6 (`::1`) ile dener ve
  her bağlantı yaklaşık 2 sn gecikir (ölçüm: 2065 ms → 8 ms).
- Her kameranın `checks` alanı açık KKD kontrollerini tutar: `helmet` (baret), `vest` (yelek). Varsayılan `["helmet"]`;
  en az biri gerekir (boş liste, `null` ya da bilinmeyen değer 422), tekrarlar atılır, sıra sabittir (`helmet`, `vest`).
  `POST/PATCH /api/cameras` kabul eder, kamera yanıtlarında ve `GET /api/internal/cameras`'ta döner; dedektör baret/yelek
  kontrolünü buna göre açar. `PATCH`'te gönderilmezse değişmez. Mevcut kameralar migration'la `["helmet"]` alır.
- `GET /api/internal/cameras` yalnızca aktif kameraları döner; her kamerada `checks` ve `zones` (aktif bölgeler, id sırasıyla,
  `id`, `name`, `polygon` 0–1 normalize `[x, y]`, `rule_type`) bulunur, bölgesi yoksa `[]`. Dedektör bunu 30 sn'de bir çeker:
  silinen bölgeye bu sürede gelen olay yine kabul edilir.
- Dedektör kurulumu için `detector/README.md`'ye bakın.

## Uçlar
Hepsi `/api` önekiyle başlar (WebSocket hariç). Parametreler, örnekler ve yanıtlar için **/docs**.

| Grup | Uçlar |
|---|---|
| Giriş | `POST /api/auth/login` (form-encoded) |
| Olaylar | `GET /api/events`, `/events/stats`, `/events/{id}`, `/events/{id}/snapshot`, `/events/{id}/analysis`, `PATCH /events/{id}/status` |
| Kameralar | `GET/POST /api/cameras`, `PATCH /cameras/{id}`, `GET /cameras/{id}/stream` |
| Bölgeler | `GET/POST /api/zones`, `DELETE /zones/{id}` |
| Kullanıcılar, denetim | `GET/POST /api/users`, `GET /api/audit-logs` (yalnızca admin) |
| Asistan | `POST /api/assistant/query`, `GET /api/agents/status` |
| Dedektör | `POST /api/internal/events`, `GET /api/internal/cameras` (`X-API-Key` ile; her kamerada `checks` ve aktif `zones`) |
| Canlı alarm | `WS /ws/alarms?token=<JWT>` (`/api` öneksiz) |
| Sağlık | `GET /health` |

Korumalı uçları Swagger'da denemek için sağ üstteki **Authorize** düğmesine kullanıcı adı ve parolayı girin.
Liste uçları giriş yapmış herkese, yazma uçları ve kullanıcı listesi yalnızca admin'e açıktır.

## Veritabanı (Alembic)
Şema yalnızca migration ile değişir; tablolar `alembic upgrade head` ile oluşur.

Branch çektikten sonra (yeni paket veya migration gelmiş olabilir):
```powershell
pip install -r requirements.txt
alembic upgrade head
```

Model değiştirdikten sonra yeni migration:
```powershell
alembic revision --autogenerate -m "kısa açıklama"
alembic upgrade head
```
İkinci komuttan önce `alembic/versions/` altındaki yeni dosyayı gözden geçirin.
Hangi migration'da olduğunuzu görmek için: `alembic current`

## PostgreSQL ile çalıştırma
Geliştirmede SQLite, üretimde PostgreSQL kullanılır. Kod ikisinde de aynıdır; yalnızca `DATABASE_URL` değişir.
Sürücü (`psycopg`) `requirements.txt` içindedir.

1. Veritabanını oluşturun (kullanıcı adı ve parolayı kendinize göre değiştirin):
```sql
CREATE USER kullanici WITH PASSWORD 'sifre';
CREATE DATABASE baret OWNER kullanici;
```
2. `.env` içinde SQLite satırının yerine yazın:
```
DATABASE_URL=postgresql+psycopg://kullanici:sifre@localhost:5432/baret
```
3. Tabloları oluşturun ve örnek veriyi yükleyin:
```powershell
alembic upgrade head
python -m app.scripts.seed
```

Migration'lar PostgreSQL 16'da denendi: `alembic upgrade head` (4 migration, 9 tablo), `downgrade base` ve yeniden `upgrade`, seed.
Test paketinin tamamı da PostgreSQL 16'da geçti (Cudi, test sırasında `conftest.py`'deki URL değiştirilerek). Test paketinde
PostgreSQL modu yoktur; `pytest` her zaman bellek içi SQLite kullanır.

PostgreSQL'de testleri çalıştırırken:
- Açık bağlantılar `DROP TABLE` ifadelerini kilitleyebilir (bağlantı bırakılmadığı sürece DROP bekler). Her testten sonra oturum ve bağlantılar kapatılmalıdır.
- Her testten önce şema sıfırlanmalıdır (tabloları silip yeniden oluşturmak ya da `alembic downgrade base` + `upgrade head`); aksi hâlde önceki testin verisi sonrakini etkiler.

## Testler
Test paketleri çalışma ortamı için gerekmez; ayrı dosyadadır. Testler **`backend` klasöründe** çalıştırılmalıdır:
```powershell
pip install -r requirements-dev.txt
pytest
```
Proje kökünden `pytest` çalıştırırsanız `detector/` testleri de toplanır .

## Bağımlılık güvenlik kontrolü
`pip-audit` geliştirme bağımlılıklarındadır (`pip install -r requirements-dev.txt`). Çalışma ortamı bağımlılıklarını taramak için:
```powershell
pip-audit -r requirements.txt
```

## Olay görüntüsü temizliği
Olay görüntüleri `SNAPSHOT_RETENTION_DAYS` gün (varsayılan 30, `0` = kapalı) saklanır. Süresi dolan olayların
görüntü dosyası silinir ve `snapshot_path` boşaltılır; olay kaydı kalır, ön yüz yer tutucu gösterir.
Hiçbir olaya bağlı olmayan ve 1 günden eski dosyalar da silinir. Yalnızca `MEDIA_DIR/snapshots` altında çalışır.
```powershell
python -m app.scripts.cleanup_snapshots --dry-run
python -m app.scripts.cleanup_snapshots
python -m app.scripts.cleanup_snapshots --days 14
```
`--dry-run` hiçbir şeyi silmez, yalnızca ne silineceğini sayar. Çalışınca silinen dosya sayısını ve boşalan
bayt miktarını yazar ve en az bir dosya sildiyse audit kaydına `snapshots.cleaned` ekler (dry-run'da ve hiçbir şey silinmediyse eklemez).

Windows Görev Zamanlayıcı ile her gün 03:00'te çalıştırmak için (yolları kendi kurulumunuza göre değiştirin):
```powershell
schtasks /Create /TN "Snapshot Temizligi" /SC DAILY /ST 03:00 /TR "cmd /c cd /d C:\yol\backend && .venv\Scripts\python.exe -m app.scripts.cleanup_snapshots"
```
Görev, `backend` klasöründe (`.env` ve `MEDIA_DIR` göreli yolu için) çalışmalıdır.

## Sık karşılaşılan sorunlar

**`JWT_SECRET_KEY` hatası (uygulama ya da `alembic` açılmıyor).** `.env` yok ya da `JWT_SECRET_KEY` boş/32 karakterden kısa.
`copy .env.example .env` yapın ve anahtar üretip yazın (bkz. [Kurulum](#kurulum)).

**Terminal yanlış klasörde.** Komutlar `backend` içinde çalışmalıdır. Yanlış klasörde `.env` bulunamaz (aynı `JWT_SECRET_KEY` hatası),
`app.db` ve `media` yanlış yerde oluşur, `alembic` ve `python -m app.scripts...` modülü bulamaz.
Kökte `pytest` çalıştırmak `detector/` testlerini de toplar. Her zaman `cd backend` ve `.venv\Scripts\activate` ile başlayın.

**Dedektöre bağlanırken her istek ~2 sn gecikiyor.** `DETECTOR_STREAM_URL` içinde `localhost` kullanmışsınız; `127.0.0.1` yazın.

**Hata kodları**
- **401:** Token yok, süresi dolmuş ya da geçersiz; kullanıcı adı/parola yanlış; internal uçlarda `X-API-Key` yok ya da yanlış. Yeniden giriş yapın.
- **403:** Giriş yaptınız ama yetkiniz yok (örneğin operatörün yazma uçlarını ya da kullanıcı listesini çağırması). Admin ile giriş yapın.
- **503:** Gerekli ayar ya da dış servis yok:
  `INTERNAL_API_KEY` boş (internal uçlar), `DETECTOR_STREAM_URL` boş ya da dedektöre ulaşılamıyor (kamera akışı),
  `GEMINI_API_KEY`, `GROQ_API_KEY` ve `OPENAI_API_KEY`'in üçü de boş ya da denenen sağlayıcıların (Gemini, Groq, OpenAI uyumlu) hiçbiri yanıt veremiyor (asistan ve analiz).
  Ücretsiz katmanda Gemini yoğun saatlerde 503 verebilir; Groq'un dakikalık kotası birkaç soruda dolup 429 verebilir.
  Anahtarı olan sağlayıcıların hepsi aynı anda hata verirse asistan 503 döner; bir dakika sonra yeniden deneyin.
- **504:** Asistan sorusu ya da analiz `ASSISTANT_TIMEOUT_SECONDS` içinde bitmedi.
- **500:** Beklenmeyen sunucu hatası. Yanıt yalnızca `{"detail": "Beklenmeyen sunucu hatası"}` döner (CORS başlığıyla, ön yüz hatayı gösterebilir); ayrıntı backend logundadır.
