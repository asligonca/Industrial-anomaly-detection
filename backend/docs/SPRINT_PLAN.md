# Backend Sprint Planı — Akıllı Endüstriyel Güvenlik Sistemi

Sorumlu: Berkay Gündoğan · Son güncelleme: 3 Aralık 2026
Kaynak doküman: https://claude.ai/artifact/NGXrmUzDrS4cNsjNyECM2F

## Özet

Backend işi 2 Kasım 2026 – 17 Ocak 2027 arasında 6 sprintte (11 hafta) bitiyor. Sonunda tek komutla ayağa kalkan, alarmları panele anlık ileten ve ajanlara veri sağlayan bir API olacak.

Backend'in üç işi var:

- **Veriyi tutmak:** kullanıcılar, kameralar, yasaklı bölgeler, anomali olayları, alarm kararları.
- **Olayları dağıtmak:** YOLO modülünden gelen olayı kaydedip WebSocket ile panele anında iletmek.
- **Ajanlara veri sağlamak:** Gemini ajanlarının çağıracağı fonksiyonlar ("son 1 saatteki ihlaller" gibi) backend servisleridir.

| Sprint | Tarih | Konu |
| --- | --- | --- |
| S0 | 2–8 Kasım | Ortam ve temel — **tamamlandı** |
| S1 | 9–22 Kasım | Veritabanı şeması ve CRUD |
| S2 | 23 Kasım – 6 Aralık | Kimlik doğrulama ve yetkiler |
| S3 | 7–20 Aralık | Olay akışı ve canlı alarm |
| S4 | 21 Aralık – 3 Ocak | Ajan araçları ve mevzuat RAG |
| S5 | 4–17 Ocak | Docker, test, güvenlik, README |
| Demo | 17 Ocak | 1. dönem demosu |

## Sprint 0 — Ortam ve temel (2–8 Kasım) ✅

- [x] Python 3.13 + `backend\.venv`
- [x] Paketler sürümleriyle `requirements.txt`'te (FastAPI 0.162, SQLAlchemy 2.1.6, uvicorn 0.54, pydantic-settings 2.16)
- [x] `backend/` klasör yapısı (`app/api`, `app/core`, `app/db`, `app/models`, `app/schemas`, `tests`)
- [x] `.gitignore`, `.env.example`, `backend/README.md`
- [x] `GET /health` → `{"status": "ok"}`
- [x] FastAPI tutorial ve SQLAlchemy ORM pratiği
- [x] PR #1 merge edildi

## Sprint 1 — Veritabanı şeması ve CRUD (9–22 Kasım)

**Hedef:** Aslı'nın panelde gerçek API'den örnek veri gösterebilmesi.

Tablolar (FE-12 / #25 kararları işlendi):

| Tablo | Temel sütunlar | Not |
| --- | --- | --- |
| `users` | id, username, password_hash, role, is_active, last_login_at, created_at | role: `admin` / `operator`; parola en az 8 karakter; `password_hash` hiçbir yanıtta dönmez |
| `cameras` | id, name, area, location, stream_url, is_active, checks (JSON), created_at | `checks`: açık KKD kontrolleri, `helmet` / `vest` değerlerinden en az biri, varsayılan `["helmet"]` (DB `server_default`; mevcut kameralar migration'la `["helmet"]` alır), tekrarlar atılır, sıra sabit (helmet, vest); `area` serbest metin (String(50)); silme = soft delete (`is_active=False`); `code` ("KAM-03") DB'de yok, yanıtta `id`'den üretilir; `stream_url` içindeki parola yanıtta maskelenir (`rtsp://kullanici:***@...`) |
| `zones` | id, camera_id → cameras, name, polygon (JSON), rule_type, is_active | silme = soft delete (`is_active=False`), eski olaylar bölgesini kaybetmesin diye; polygon `[[x, y], ...]`, 0–1 normalize; liste varsayılan olarak yalnızca aktif bölgeleri döner; rule_type enum: restricted, ppe_helmet_vest, ppe_helmet, ppe_vest, forklift_proximity, smoke_fire, person_near_equipment (Cudi ile netleşecek) |
| `anomaly_events` | id, camera_id, zone_id, type, severity, confidence, bbox (JSON), snapshot_path, track_id, model_version, status, created_at | status: `new` / `reviewing` / `confirmed` / `false_alarm`; severity: `critical` / `high` / `medium` / `info` (backend `type`'tan doldurur); `bbox` = `[x1, y1, x2, y2]`, 0–1 normalize; `code` ("OLY-014") ve `snapshot_url` DB'de yok, yanıtta üretilir; `type` enum'u şimdilik restricted_zone, no_helmet, no_vest (diğerleri Cudi ile netleşince; `smoke_fire`/`smoke_detected` adı tekleşecek) |
| `alarm_actions` | id, event_id, user_id, from_status, to_status, note, created_at | olayın durum geçmişi; `GET /api/events/{id}` yanıtında `actions` olarak döner. Yanıt biçimi: `{id, event_id, from_status, to_status, note, user: {id, username} \| null, created_at}` (`user_id` yerine `user`; kullanıcı silinmişse `null`), eskiden yeniye |
| `agent_logs` | id, user_id → users, query, response, created_at | Sprint 4'te; yalnızca başarılı asistan yanıtları |
| `event_analyses` | id, event_id → anomaly_events (unique), steps (JSON), total_ms, created_at | Sprint 4'te; olay başına tek ajan analizi |
| `audit_logs` | id, user_id (null olabilir), action, target_type, target_id, details (JSON), created_at | Sprint 2'de; yönetim işlemleri ve durum değişiklikleri |

### 1. hafta — modeller ve Alembic
- [x] Branch: `feature/db-models`
- [x] `app/db/base.py` (Base, naming convention) ve `app/db/session.py` (engine, SessionLocal, `get_db`, SQLite foreign key)
- [x] Enum'lar + `User`, `Camera`, `Zone` modelleri
- [x] `AnomalyEvent`, `AlarmAction` modelleri
- [x] `anomaly_events` tablosunda `(camera_id, created_at)` bileşik index + `status` index (küçük tablolarda index yok, foreign key sütunlarında var)
- [x] **Alembic** kurulumu + ilk migration; şema değişikliği hep migration ile
- [x] PR #27 (`Refs #25`) main'e birleştirildi (merge commit `0e73726`)

### 2. hafta — şemalar ve uçlar
- [x] Her tablo için Pydantic şemaları: `Create`, `Update`, `Read` (olay ve alarm kaydı için yalnızca `Read`; olayı dedektör oluşturur, Sprint 3)
- [x] CRUD uçları (`/api` önekiyle), tüm listeler `{items, total, limit, offset}`:
  - `GET /api/cameras`, `POST /api/cameras` `{name, area, location?, stream_url, is_active?, checks?}` → 201, `PATCH /api/cameras/{id}` (kısmi) → 200
  - Kamera yanıtında `code` ("KAM-03") ve maskeli `stream_url`; PATCH'te `stream_url` gönderilmezse eskisi korunur
  - `GET /api/zones` (yalnızca aktifler), `POST /api/zones` `{name, camera_id, rule_type, polygon}` → 201 (polygon zorunlu), `DELETE /api/zones/{id}` → 204, soft delete
- [x] `GET /api/events`: filtre + sayfalama, yanıt `{items, total, limit, offset}`; ek olarak `zone_id` (çoklu) filtresi; bilinmeyen `type` 422 değil boş sonuç
  - Filtreler: `camera_id`, `area`, `from`/`to`; çoklu değer tekrar eden parametreyle (`?status=new&status=reviewing`, `?severity=high&severity=critical`, `?type=no_helmet&type=no_vest`)
  - `from`/`to` saat dilimli ISO tarih-saat; backend UTC'ye çevirir; `to` dahil
  - `q` araması: olay kodu (`OLY-014` ya da `14`), kamera adı ve kamera kodu (`KAM-03`); Türkçe tür adlarını ön yüz tür koduna çevirir
  - `total` = filtrelenmiş toplam
  - Sıralama: `?sort=-created_at` (varsayılan); izinli alanlar `created_at`, `severity` (critical > high > medium > info), `confidence`
  - Liste öğesi: `code`, `camera: {id, name, area}`, `snapshot_url` dahil (`selectinload` ile, N+1 olmadan)
- [x] `GET /api/events/{id}`: ayrıca `zone: {id, name} | null`, `model_version`, `bbox`, `actions` geçmişi
- [x] `GET /api/events/stats`: `by_type`, `by_camera`, `by_day`, `by_hour`; gruplama İstanbul saatine göre, `by_hour` her zaman 24 kayıt (boş saatler 0), `from`/`to` uygulanır
- [x] SQLite'tan gelen tarihleri yanıtta UTC (`Z`) olarak döndür
- [x] `seed.py`: 3 kamera, 50 sahte olay (`model_version`, `bbox` dolu); demo kullanıcılar en az 8 karakterli parolayla (ör. `admin1234`)
- [x] `pytest` + `TestClient` ile ilk testler (`requirements-dev.txt`; kamera, bölge, kullanıcı uçları)
- [x] ER diyagramı (dbdiagram.io) → forma ekle (raporda Şekil 3.2)

**Sprint sonu çıktısı:** Swagger'dan kamera eklenip olay listesi filtrelenebiliyor; formun veritabanı bölümü dolu.

## Sprint 2 — Kimlik doğrulama ve yetkiler (23 Kasım – 6 Aralık)

**Hedef:** Operatör ve admin farklı yetkilerle giriş yapabilsin.

- [x] Parolaları bcrypt ile hash'le (`pwdlib` ya da `passlib[bcrypt]`)
- [x] `python-multipart` paketini ekle (ön yüz girişi form-encoded gönderiyor: FastAPI `OAuth2PasswordRequestForm`)
- [x] `POST /api/auth/login` (form: `username`, `password`) → `{access_token, token_type: "bearer", user: {id, username, role}}`; JWT içinde `role` claim'i; ömür 30–60 dk (`PyJWT`); `last_login_at` güncellenir
- [x] Kullanıcı uçları (yalnızca admin): `GET /api/users` (liste zarfıyla), `POST /api/users` `{username, password, role}` → 201; aynı ad → 409; parola en az 8 karakter. Düzenleme/silme şimdilik yok
- [x] Yazma uçları (kamera, bölge, kullanıcı) yalnızca admin; operatör → 403
- [x] `get_current_user` ve `require_role("admin")` dependency'leri
- [x] Yetkiler: admin → kullanıcı/kamera/bölge yönetimi, loglar; operatör → olayları gör, alarm durumunu değiştir
- [x] `PATCH /api/events/{id}/status`, gövde `{status, note?}` → `alarm_actions` kaydı; yanıt güncel olay detayı; admin ve operatör; olay yoksa 404; not kırpılır, boşsa `null`, en fazla 500 karakter
  - Geçişler: new → reviewing | confirmed | false_alarm; reviewing → new | confirmed | false_alarm; confirmed / false_alarm → reviewing. Diğerleri `409 Conflict`
- [x] `audit_logs` modeli + `GET /api/audit-logs` (admin): `{id, user: {id, username} | null, action, target_type, target_id, details, created_at}`
  - `action`: `user.login`, `user.created`, `event.status_changed` (`details: {from, to}`), `camera.created|updated|activated|deactivated`, `zone.created|deactivated`; `target_type`: `event | camera | zone | user`
  - Kod döner, metin değil; Türkçe metni ön yüz üretir. `details` içinde görüntü etiketi (ör. `{"label": "KAM-07"}`)
  - Sayfalama: `{items, total, limit, offset}`; en yeni üstte
  - `action` ve `target_type` DB'de düz String (Enum/CHECK yok); yeni kodlar migration gerektirmez, doğrulama kodda
  - Kayıt, işlemin kendisiyle aynı commit'te yazılır; `camera.updated` yalnızca bir alan gerçekten değiştiğinde (maskeli `stream_url`'in aynen geri gelmesi değişiklik sayılmaz)
- [x] CORS: sadece frontend adresi (`http://localhost:5173`)
- [x] İlk admin komutu: `python -m app.scripts.create_admin --username admin`
- [x] Testler: yanlış parola, süresi dolmuş token, yetkisiz erişim

## Sprint 3 — Olay akışı ve canlı alarm (7–20 Aralık)

**Hedef:** Kayıtlı videoda baretsiz kişi görününce 1–2 saniye içinde panelde alarm.

- [x] Cudi ile olay JSON formatı (`multipart/form-data`: `data` JSON + isteğe bağlı `snapshot` JPEG): `camera_id`, `type`, `confidence`, `bbox`, `track_id`, `model_version`, `timestamp` (UTC, saat dilimli), `zone_id`, `event_id` (UUID)
- [x] `POST /api/internal/events` (`X-API-Key` başlığı, `INTERNAL_API_KEY`; anahtar ayarlı değilse 503, yanlışsa 401). Yeni olay 201; `created_at` = `timestamp`, sunucu saatinden 60 sn'den fazla ilerideyse sunucu saati; kamera yok/pasif, bölge başka kameranın, tür bilinmiyor → 422; `event.created` audit kaydı (kullanıcı `null`)
- [x] Tekrar gönderim: `anomaly_events.event_id` (String(36), unique); aynı `event_id` yeniden gelirse yeni kayıt açılmaz, 200 + mevcut olay
- [x] Kare görüntüsü `MEDIA_DIR/snapshots/`'a rastgele adla (yalnızca JPEG, en fazla 5 MB, aşarsa 413), DB'de sadece göreli yol; yazılamazsa olay görüntüsüz kaydedilir
- [x] Tekrar alarm bastırma: aynı `camera_id` + `track_id` + `type` için `DUPLICATE_WINDOW_SECONDS` (30) içinde yeni kayıt açma, 200 + mevcut olay; `track_id` null ise bastırma yok
- [x] `GET /api/internal/cameras` (aynı anahtar): `[{id, stream_url, is_active, checks, zones}]`, yalnızca aktif kameralar, parola açık (dedektör bağlanabilsin diye); `zones` = kameranın aktif bölgeleri id sırasıyla `[{id, name, polygon, rule_type}]` (bölgesi yoksa `[]`, `rule_type` süzülmez; dedektör #53 30 sn'de bir çeker)
- [x] `WS /ws/alarms?token=<JWT>`: mesaj `{"type": "event.created" | "event.updated", "data": AnomalyEvent}` (`EventRead`)
  - `event.created` yalnızca yeni olayda (201), `event.updated` durum değişince; ikisi de commit'ten sonra, geri alınan işlemde mesaj yok
  - Token yok/geçersiz/kullanıcı pasif → bağlantı kabul edilip 1008 ile kapanır; token'ın `exp` anında da 1008
  - Tek süreçli bellek içi yayın (birden çok worker kapsam dışı); her istemcinin kendi kuyruğu (100), taşarsa 1013
  - `uvicorn.error` logundaki WS satırında da `token` maskelenir
- [x] `GET /api/cameras/{id}/stream?token=<JWT>` (MJPEG, MVP): dedektörün `/stream/{id}` akışını `DETECTOR_STREAM_URL` + `DETECTOR_STREAM_KEY` (`X-API-Key`) ile açıp aynı `Content-Type` ile aktarır
  - Token yok/geçersiz 401; kamera yok/pasif 404; dedektöre ulaşılamaz, 503 döner ya da adres ayarlı değilse 503; dedektör 404 → 404, diğer → 502
  - İzleyici ayrılınca dedektör bağlantısı kapanır; `httpx` artık `requirements.txt`'te
  - `DETECTOR_STREAM_URL` örneği `http://127.0.0.1:8001`: Windows'ta `localhost` önce IPv6'yı (`::1`) denediği için bağlantı ~2 sn gecikiyordu (2065 ms → 8 ms)
- [x] `GET /api/cameras` öğelerinde `online: bool | null`: dedektörün `/health` ucundan (0,5 sn zaman aşımı, 5 sn önbellek); pasif kamera ya da `/health`'te olmayan kamera `false`, dedektör adresi yok ya da ulaşılamıyorsa `null`; POST/PATCH yanıtında yok
- [x] Kamera başına `checks` (`helmet`, `vest`; varsayılan `["helmet"]`): `POST` (boş liste/bilinmeyen değer 422), `PATCH` (gönderilmezse değişmez; `null`/boş liste 422), tüm kamera yanıtlarında ve `GET /api/internal/cameras`'ta döner; dedektör (#56) baret/yelek kontrolünü buna göre açar; değişiklik `camera.updated` audit kaydı yazar; seed: KAM-01 `["helmet"]`, KAM-02/03 `["helmet","vest"]` (var olan kameraya dokunmaz)
- [x] `GET /api/events/{id}/snapshot?token=<JWT>`: olay görüntüsünü döner; `snapshot_url` bu adresi gösterir, görüntü yoksa `snapshot_url: null`
- [x] Snapshot servis etme: `snapshot_url` `?token=<JWT>` ile korunur (`<img>` başlık gönderemez); dosya yolu `MEDIA_DIR` dışına çıkamaz; uvicorn erişim logunda `token` parametresi maskelenir
- [ ] (İleride) görüntü/akış için ana JWT yerine kısa ömürlü token: `POST /api/cameras/{id}/stream-token`
- [x] Dedektör `bbox`'ı 0–1 normalize `[x1, y1, x2, y2]` ve `model_version` ile gönderir
- [x] Dedektör ayrı süreçte

## Sprint 4 — Ajan araçları ve mevzuat RAG (21 Aralık – 3 Ocak)

**Hedef:** "Son 1 saatte A bölgesinde kaç ihlal oldu?" sorusuna doğru yanıt.

- [x] Ajan araçları (`app/agents/tools.py`): `get_events`, `get_event_summary`, `get_camera_status`, `acknowledge_alarm` (yalnızca `new` olaya öneri; onaylanınca → `reviewing`); `TOOLS` kayıt defteri + `run_tool`
- [x] Emre ile Gemini function calling bağlantısı (declaration'lar `TOOLS` şemalarından): `app/agents/assistant.py` içindeki `answer_query` ve `analyze_event` (şimdilik `AssistantUnavailable` fırlatan yer tutucu; sözleşme docstring'de)
- [x] `POST /api/assistant/query` `{query}` (1–500 karakter) → `{answer, actions}`; `actions` sadece öneri, uygulama ön yüz onayıyla `PATCH /api/events/{id}/status` üzerinden; giriş yapmış herkes; başarılı yanıtlar `agent_logs`'a
- [x] Ayarlar: `GEMINI_API_KEY`, `GEMINI_MODEL`, `ASSISTANT_TIMEOUT_SECONDS` (20), `ASSISTANT_RATE_LIMIT_PER_MINUTE` (10)
- [x] Gemini anahtarı sadece backend `.env`'de (ayar hazır); LLM'e görüntü değil metaveri (Gemini bağlantısıyla)
- [x] Timeout + hız sınırı: kullanılamıyor 503, süre aşımı 504, dakikalık sınır 429 + `Retry-After` (kullanıcı başına, bellek içi, tek süreç)
- [ ] PostgreSQL + pgvector; `regulation_chunks` ve `search_regulations(query)`
- [x] Olay analizi `GET /api/events/{id}/analysis` → `{event_id, steps: [{agent, at, text}], total_ms}`; ayrı `event_analyses` tablosu, ilk istekte üretilip saklanır; olay yoksa 404, üretilemezse 503 / 504 (kayıt açılmaz)
- [x] `GET /api/agents/status`: Gözcü dedektörün `/health` ucundan (ulaşılamazsa `down`, sayılar `null`); Mevzuat ve Koordinatör `GEMINI_API_KEY`, `GROQ_API_KEY` ve `OPENAI_API_KEY`'in üçü de boşsa `down`, en az biri doluysa `idle` (anahtarın geçerliliği sınanmaz); `decisions_today` = bugün (İstanbul) kaydedilen analiz; `rules`, `ms_per_frame` şimdilik `null`; `busy` henüz üretilmiyor
- [x] OpenAI uyumlu sağlayıcı (#58): `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `OPENAI_MODEL`; deneme sırası `LLM_PROVIDER_ORDER` (varsayılan `gemini,groq,openai`; anahtarı olmayan atlanır, yedek Gemini modelleri en sonda); anahtar loglarda maskeli (anahtarı içeren hata metni yazılmaz, yalnızca hata türü yazılır)

## Sprint 5 — Docker, test, güvenlik, README (4–17 Ocak)

- [ ] `Dockerfile` + `docker-compose.yml` (backend, PostgreSQL/pgvector, frontend)
- [x] Test kapsamı: auth, filtreler, WebSocket, yetkiler
- [x] Güvenlik: snapshot saklama süresi: `SNAPSHOT_RETENTION_DAYS` + `python -m app.scripts.cleanup_snapshots [--days N] [--dry-run]` (`snapshots.cleaned` audit kaydı)
- [x] Güvenlik: `pip-audit -r requirements.txt` (`requirements-dev.txt`'te sabit sürüm); açık bulunmadı
- [x] Güvenlik: audit log
- [x] Güvenlik: loglarda kişisel veri yok: parola, token, `X-API-Key`, Gemini anahtarı, `stream_url` parolası, soru ve model yanıtı loga yazılmaz; asistan hata metni anahtar ya da soru içeriyorsa yalnızca türü yazılır, DB hatalarında SQL parametreleri gizli (`hide_parameters`); `tests/test_log_privacy.py`
- [ ] Güvenlik: HTTPS
- [x] README ve Swagger açıklamaları
- [ ] Uçtan uca demo provası

## API sözleşmesi — genel kurallar (#25)

- REST uçları `/api` önekiyle; `/health`, `/docs`, `WS /ws/alarms` öneksiz
- Liste uçları `{"items": [...], "total": n, "limit": n, "offset": n}` döner; `total` filtrelenmiş toplam; varsayılan limit 50, en fazla 200
- Kamera ve olay için okunabilir kod (`KAM-03`, `OLY-014`) yanıtta `id`'den üretilir
- Polygon ve bbox 0–1 normalize
- Yazma uçları yalnızca admin (operatör 403); bölge silme 204 + soft delete
- Tarihler UTC, ISO 8601 (`2026-11-05T10:30:00Z`); alan adları snake_case
- Tarayıcının başlık gönderemediği yerlerde (WS, `<img>`) JWT `?token=` ile
- type → severity (ilk sürüm): restricted_zone → critical, no_helmet → high, no_vest → medium; `info` ihlal olmayan olaylar için
- `area` = grup (Üretim / Depo …), `location` = kameranın tam yeri
- Ajan tarafı (Emre): `/api/assistant/query`, `/api/events/{id}/analysis`, `/api/agents/status`
- Model: YOLO11s (`yolo11s-helmet-v1`)
- Yanıtta `snapshot_path` (sunucu yolu) dönmez; `snapshot_url` görüntü yoksa `null`. `track_id`, kamera `location` ve `stream_url` de `null` olabilir
- Giriş isteği form-encoded (`application/x-www-form-urlencoded`)

## Tamamlanma tanımı

- [ ] Kod ayrı branch'te, bir ekip arkadaşı PR'ı inceledi ve merge edildi
- [ ] En az bir test yazıldı ve geçiyor
- [ ] Endpoint Swagger'da açıklamasıyla görünüyor
- [ ] Gerekirse README güncellendi
- [ ] Kullanan kişi (Aslı/Cudi/Emre) kendi tarafından denedi
