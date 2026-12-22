# Baret İhlal Dedektörü

Kamera veya video akışını YOLO modeliyle işler, kişileri kareler arasında takip eder
(ByteTrack), kesinleşen baretsiz (ve isteğe bağlı yeleksiz) durumlarını backend'e olay olarak gönderir.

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

## Yasaklı bölge

`zones.enabled: true` olunca, panelde `restricted` (yasaklı) türünde bölgesi olan kameralarda
kişiler ayrıca hazır bir modelle (`yolo11s.pt`, COCO "person" sınıfı) bulunur. Kişinin **ayak
noktası** (kutunun alt ortası) bölge çokgeninin içindeyse kişi bölgede sayılır; kafanın değil,
basılan yerin önemli olduğu için.

- Kural baretteki ile aynı: kişi son `window_frames` görünümünün en az `min_hits` tanesinde
  bölgedeyse ihlal kesinleşir, o kişi o bölge için bir kez raporlanır. Sınırda bir anlık
  geçişler ve kimlik değişimleri olay üretmez.
- Olay: `type: restricted_zone`, `zone_id` bölgenin id'si, `bbox` kişinin kutusu.
- Bölgeler backend'den (`GET /api/internal/cameras` cevabındaki `zones`) `refresh_s` saniyede bir
  yenilenir; panelde eklenen ya da silinen bölge bu sürede devreye girer. Backend'e ulaşılamazsa
  eldeki bölgelerle devam edilir. Test için `source: config` ile bölgeler yapılandırmadan da verilebilir.
- Kişi modeli yalnızca yasaklı bölgesi olan kamerada yüklenir ve çalışır; bölgesi olmayan kamera
  hız kaybetmez. Kişi modeli `person_stride` karede bir çalışır (varsayılan 2): kişiler kafa kutusu
  kadar hızlı değişmez, arada son kutular kullanılır. Aynı koşulda 1'e göre bölgeli kamerada %25-30 hız.
- Darboğaz çoğunlukla işlemcidir (model çağrısı, takip, kare hazırlama), ekran kartı değil
  (ölçümde ekran kartı %4–11 kullanımda).
- Dizüstü bilgisayar pildeyken işlemci ve ekran kartı kısılır, FPS birkaç kat düşer. Demo ve ölçüm
  şarjda yapılmalı. RTX 4060 Laptop, 3 video kamera, 2'sinde yasaklı bölge, `person_stride: 2`:

  | | Bölgesiz kamera | Bölgeli kamera | Tek model çağrısı |
  |---|---|---|---|
  | Şarjda | 20–26 FPS | 13–18 FPS | ~10 ms |
  | Pilde | ~6 FPS | ~3–4 FPS | ~70 ms |

  Kural 15 görünümün 10'unda kesinleştiği için 13 FPS'te bile ihlal ~1 sn içinde düşer.
- Canlı görüntüde yasaklı alan yarı saydam kırmızı; bölgedeki kişi turuncu sayaçla
  (`bolgede 6/10`), kesinleşince kırmızı `YASAK BOLGE` ile, bölge dışındaki kişi ince gri çizilir.
- Herkes ihlal sayılır: dedektör kişinin kim olduğunu bilmez (yetkili personel ayrımı yok).

## Yelek

Kamerada `checks` listesinde `vest` varsa kişiler kişi modeliyle (yasaklı bölgeyle aynı model ve
`zones.person_*` ayarları), yelekler ayrı yelek modeliyle bulunur. Kişinin **gövdesinde** yelek
kutusu yoksa kişi yeleksiz sayılır.

```yaml
cameras:
  - {camera_id: 2, source: rtsp://..., checks: [helmet, vest]}   # varsayılan: [helmet]
vest:
  weights: weights/vest.pt          # Drive: BaretProjesi/training_runs/vest_yolo11s_v1/weights/best.pt
```

- Yelek modelinin `no_vest` sınıfı kullanılmaz (testte zayıf: mAP50 0.52). Karar "gövdede yelek
  kutusu var mı" sorusuyla verilir: yelek kutusunun en az yarısı kişi kutusunun içinde ve merkezi
  kişinin gövde bandında (yüksekliğin %12–75'i) olmalı. Yanındaki kişinin yeleği sayılmaz.
- Uzaktaki küçük kişi (`vest.min_person_height`, kare yüksekliğinin %12'sinden kısa) ve karenin üst
  ya da alt kenarından kesilmiş kişi için karar verilmez; o karelerde sayaç ilerlemez.
- Kural baretteki ile aynı (15 görünümün 10'u, kimlik değişimine karşı koruma). Olay:
  `type: no_vest`, `bbox` kişinin kutusu, `confidence` kişi tespitinin ortalama güveni.
- Yelek modeli test seti: yelek P 0.91 / R 0.81 / mAP50 0.90. Kişi başına "gövdede yelek yok"
  kararı (etiketli kişi kutularıyla): yeleksizlerin %90'ı yakalanıyor, kesinlik %80.
- **Bilinen zayıflık:** eğitim verisi neredeyse tamamen sarı/turuncu reflektörlü yelek. Mavi iş
  yeleği ve tulum çoğunlukla yeleksiz sayılır; böyle kameralarda `vest` açılmamalı.
- Canlı görüntüde yelekli kişi yeşil, yeleksiz görülen turuncu sayaçla (`yeleksiz 6/10`),
  kesinleşince kırmızı `YELEK YOK` ile çizilir.
- `checks: [vest]` olan kamerada baret modeli hiç yüklenmez.
- **Panelden seçim:** `zones.enabled: true` ve `zones.source: backend` iken dedektör, bölgelerle
  aynı istekte (`GET /api/internal/cameras`, `refresh_s` saniyede bir) kamera başına `checks`
  alanını da okur. Panelde Baret / Yelek seçimi değişince en geç `refresh_s` (30 sn) içinde,
  dedektörü yeniden başlatmadan uygulanır; gereken model ilk açılışta yüklenir. Backend bir
  kamera için `checks` göndermezse yapılandırmadaki seçim kullanılır. Yelek panelden açılacaksa
  `vest.weights` yapılandırmada dolu olmalı.
- `vest` seçili ama `vest.weights` boşsa yapılandırma başlangıçta hata verir. Model dosyası
  yoksa ya da yüklenemiyorsa dedektör çökmez: uyarı yazar, o kamerada yeleği atlar, diğer kontroller
  çalışır (seçim backend'den geldiğinde de aynı).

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
