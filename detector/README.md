# Baret İhlal Dedektörü

Kamera veya video akışını YOLO modeliyle işler, kişileri kareler arasında takip eder
(ByteTrack), kesinleşen baretsiz durumlarını backend'e olay olarak gönderir.

```
Kamera / video ─▶ YOLO11s + ByteTrack ─▶ İhlal mantığı ─▶ Kuyruk ─▶ POST /api/internal/events
                                         (aynı kişi için tek olay)      (veya events.jsonl)
```

## Kurulum

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
mkdir weights && cp /yol/best.pt weights/best.pt
cp config.example.yaml config.yaml
```

GPU için PyTorch'u CUDA sürümüyle kur: https://pytorch.org/get-started/locally/

## Çalıştırma

```bash
python -m baret_detector --config config.yaml
python -m baret_detector --config config.yaml --show   # canlı pencere
```

`--show` her kamera için bir pencere açar (çıkış: `q` veya `Esc`):

- **Yeşil:** baretli
- **Turuncu:** baretsiz görüldü, henüz kesinleşmedi (`8/10` = son pencerede 8 kez görüldü, 10'da kesinleşir)
- **Kırmızı `IHLAL`:** ihlal kesinleşti, olay gönderildi

Backend hazır değilken `sink.type: jsonl` ile olaylar `output/events.jsonl` dosyasına,
kareler `output/snapshots/` klasörüne yazılır. Backend hazır olunca:

```yaml
sink:
  type: http
  url: http://127.0.0.1:8000/api/internal/events
  api_key: ${BARET_API_KEY}
```

```bash
export BARET_API_KEY=...        # Windows: set BARET_API_KEY=...
```

`BARET_API_KEY` backend `.env`'deki `INTERNAL_API_KEY` ile aynı olmalı. Yapılandırmadaki her
`camera_id` backend'de kayıtlı ve aktif bir kamera olmalı, yoksa backend olayı `422` ile reddeder
(kayıtlı kameralar: `GET /api/internal/cameras`, aynı anahtarla).

Windows'ta adres olarak `localhost` değil `127.0.0.1` yazın: `localhost` önce IPv6'yı (`::1`)
dener, sunucu yalnızca `127.0.0.1`'i dinliyorsa her yeni bağlantı 2 sn gecikir (ölçüldü).
Aynısı backend'in `DETECTOR_STREAM_URL` ayarı için de geçerli.

## Canlı akış (panel için)

Yapılandırmada `stream.enabled: true` olunca dedektör her kamera için kutuları çizilmiş
bir MJPEG akışı sunar. Kamera yalnızca dedektörde çözülür; backend akışı panele aktarır.

| Uç | Ne döner |
|---|---|
| `GET /stream/{camera_id}` | `multipart/x-mixed-replace` MJPEG akışı (`<img src>` ile doğrudan oynar) |
| `GET /snapshot/{camera_id}` | son kare, tek JPEG |
| `GET /health` | `{"cameras": [{"camera_id", "online", "fps", "frames_processed", "events_sent"}]}` |

- `stream.api_key` doluysa her istekte `X-API-Key` başlığı (ya da `?key=`) gerekir.
  Dedektör başka makinedeyse (`host: 0.0.0.0`) anahtar mutlaka verilmeli.
- Kimse izlemiyorsa kare kodlanmaz; kamera başına kare bir kez JPEG'e çevrilip bütün
  izleyicilere gider. RTX 4060'ta ölçüm: izleyici yokken 44 FPS, varken 40 FPS (1080p video).
- Kamera durunca açık akışlar kapanır, yeni istek `503` alır.

Backend tarafı (öneri): `GET /api/cameras/{id}/stream?token=<JWT>` kullanıcıyı doğrular, sonra
`http://<dedektör>:8001/stream/{id}` akışını `X-API-Key` ile açıp gövdeyi aynen aktarır
(FastAPI `StreamingResponse` + `httpx.stream`, aynı `Content-Type` başlığıyla).

## İhlal kuralı

Aynı kişi (track) son `window_frames` görünümünün en az `min_hits` tanesinde
`no_helmet` görülürse ihlal kesinleşir ve **o kişi için bir kez** olay gönderilir.
1-2 karelik yanlış tespitler olay üretmez. Kişi `forget_after_s` saniye görünmezse unutulur.

Tracker kişiyi kaybedip yeni `track_id` verirse (ışık, buhar, bir şeyin arkasında kalma),
kaybolan kişinin yerinde `dedup_s` saniye içinde çıkan yeni ihlal aynı kişi sayılır ve
tekrar gönderilmez. O anda hâlâ görünen bir kişinin yanındaki ikinci kişi ayrıca raporlanır.

## Gönderilen olay

`multipart/form-data`, başlık `X-API-Key`:

- `data`: JSON
- `snapshot`: JPEG (tam kare, kutu çizilmemiş, en fazla 1280 px genişlik)

```json
{
  "camera_id": 3,
  "type": "no_helmet",
  "confidence": 0.91,
  "bbox": [0.74, 0.25, 0.84, 1.0],
  "track_id": 412,
  "model_version": "yolo11s-helmet-v1",
  "timestamp": "2026-12-07T10:02:17Z",
  "zone_id": null,
  "event_id": "1b9d6bcd-bbfd-4b2d-9b5d-ab8dfbbd4bed"
}
```

- `bbox`: [x1, y1, x2, y2], kare boyutuna göre 0–1
- `event_id`: ağ hatasında aynı olay tekrar gönderilirse backend bunu tekrar kaydetmemeli
- 5xx / bağlantı hatasında 1-2-4 sn aralıkla tekrar denenir; 4xx'te denenmez

## Testler

```bash
pip install pytest
python -m pytest tests
```
