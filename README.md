# LLM Destekli Çoklu Ajan Mimarisine Sahip, Sesle Yönetilebilir Akıllı Endüstriyel Güvenlik ve Anomali Analiz Sistemi

![Python](https://img.shields.io/badge/Python-3.12+-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![YOLO](https://img.shields.io/badge/YOLO11s-Ultralytics-00FFFF)
![React](https://img.shields.io/badge/React-Vite-61DAFB?logo=react&logoColor=black)
![Tailwind CSS](https://img.shields.io/badge/Tailwind-CSS-06B6D4?logo=tailwindcss&logoColor=white)
![Gemini](https://img.shields.io/badge/Google-Gemini%20API-4285F4?logo=google&logoColor=white)
![Status](https://img.shields.io/badge/durum-geliştirme%20aşamasında-orange)

> **Trakya Üniversitesi – Proje Dersi**

Endüstriyel tesislerde ve kritik alanlarda güvenlik kameralarından alınan canlı görüntü akışlarını yapay zekâ ile analiz eden, güvenlik ihlallerini otonom olarak tespit eden ve **çoklu ajan (Multi-Agent) LLM asistanı** ile **sesli komutlarla** yönetilebilen web tabanlı bir güvenlik sistemidir.

---

## Proje Özeti

- Kamera görüntüleri **YOLO** tabanlı modellerle eşzamanlı analiz edilir (yasaklı bölge ihlali, baret/yelek eksikliği vb.).
- Tespit edilen anomaliler veritabanına kaydedilir ve alarm olarak panele iletilir.
- **Gemini API** tabanlı çoklu ajan yapısı anomali verilerini yorumlar, veritabanını sorgular ve operatöre özet sunar.
- Operatör, **Speech-to-Text / Text-to-Speech** sayesinde sistemi eller serbest (hands-free) yönetebilir.
- Web tabanlı **Dashboard** üzerinden canlı kamera gridleri, alarmlar ve sesli asistan tek merkezden yönetilir.

## Çözülen Sorunlar

| Sorun | Çözüm |
|---|---|
| Operatörün onlarca kamerayı uzun süre izlemesi (alarm yorgunluğu) | Otonom anomali tespiti ile yanlış alarm oranının düşürülmesi |
| Ham verinin manuel incelenmesi | LLM asistanının olayları özetlemesi |
| Kriz anında klavye/fare ile menülerde gezinme | Sesli komut ve sesli yanıt ile eller serbest yönetim |

## Öne Çıkan Özellikler

- **Çoklu Ajan Mimarisi:** Gözcü Ajan, İSG Mevzuat Ajanı ve Koordinatör Ajan birlikte çalışır.
- **Voice Copilot:** Operatör ile sistem arasında çift yönlü sesli iletişim (STT + TTS).
- **Gerçek Zamanlı Analiz:** YOLO ile video akışlarında anlık nesne/anomali tespiti.
- **Rol Tabanlı Erişim:** JWT kimlik doğrulama ve RBAC ile Operatör / Admin ayrımı.
- **Modüler ve Ölçeklenebilir Yapı:** Özelleştirilebilir loglama ve anomali sınıflandırma altyapısı.

---

## Teknoloji Yığını

**Backend**
- Python
- FastAPI
- Ultralytics YOLO11s (baret / baretsiz, kendi eğittiğimiz model) + ByteTrack takip
- OpenCV
- SQLAlchemy
- SQLite (geliştirme) / PostgreSQL (üretim)

**Frontend**
- React.js (Vite)
- TypeScript / JavaScript
- Tailwind CSS
- Web Speech API (STT; TTS yedeği)
- Piper TTS (`tr_TR-dfki-medium` Türkçe ses, tarayıcıda ONNX Runtime ile)

**Yapay Zekâ / Servisler**
- Google Gemini API (Google AI Studio)
- Roboflow (veri seti etiketleme)
- Google Colab (model eğitimi)

**Araçlar:** VS Code, PyCharm, Git & GitHub, Trello, Discord / WhatsApp

---

## Sistem Mimarisi

```mermaid
flowchart LR
    CAM[Kamera / RTSP / video] --> DET[Dedektör - ayrı süreç<br/>OpenCV + YOLO11s + ByteTrack<br/>ihlal kuralı]
    DET -- olay + görüntü<br/>POST /api/internal/events --> API[FastAPI Backend]
    DET -- kutulu canlı akış<br/>MJPEG :8001 --> API
    API <--> DB[(Veritabanı)]
    API <--> AG

    subgraph AG[Çoklu Ajan Katmanı - Gemini]
        direction TB
        A1[Gözcü Ajan]
        A2[İSG Mevzuat Ajanı]
        A3[Koordinatör Ajan]
    end

    API <--> UI[React Dashboard]
    OP[Operatör<br/>ses / metin] <--> UI
```

## Kullanıcı Rolleri

| Rol | Yetkiler | Sınırlar |
|---|---|---|
| **Güvenlik Operatörü** | Canlı kamera izleme, sesli komut, alarmı onaylama / yanlış alarm işaretleme | Sistem ayarlarını değiştiremez |
| **Sistem Yöneticisi (Admin)** | Kullanıcı yönetimi, log inceleme, kamera (RTSP) ekleme/kaldırma | Tam yetki |

---

## Proje Durumu

- [x] Veri toplama ve model eğitimi
  - Baret: YOLO11s (helmet / no_helmet), 14.695 görüntü (11.630 / 2.005 / 1.060), Colab T4, 50 epoch.
    Test kümesi: Precision %93,6 · Recall %92,5 · mAP50 %96,0 · mAP50-95 %64,8 (no_helmet Recall %91,3)
  - Yelek: ayrı YOLO11s (vest / no_vest), 2.403 görüntü. Test kümesinde `vest` sınıfı mAP50 %90,3
- [x] Backend ve veritabanı: FastAPI, SQLite + Alembic (PostgreSQL destekli), JWT/RBAC, olay, kamera, bölge,
  kullanıcı ve denetim uçları, canlı alarm WebSocket'i
- [x] Görüntü işleme ve video akışı: dedektör (`detector/`), baret, yelek ve yasaklı bölge ihlalleri,
  kişi takibi ve tekrar alarm bastırma, kutulu canlı MJPEG akışı
- [x] Çoklu ajan ve ses entegrasyonu: Gözcü, Mevzuat ve Koordinatör ajanları (Gemini function calling,
  Groq yedek), olay analizi, sesli komut (STT) ve Türkçe sesli yanıt (TTS)
- [x] Ön yüz (Dashboard): canlı izleme, olaylar, kayıtlar, ajan akışı, admin sayfaları, bölge çizimi, sesli asistan
- [x] Test: backend 423, dedektör 61 otomatik test; ön yüz için Playwright uçtan uca testleri;
  hata analizi ve video üzerinde olay düzeyi ölçüm
- [ ] Sonraki çalışmalar: Docker ile tek komut kurulum, HTTPS ile sunucuya alma, mevzuat için vektör arama (RAG),
  sahada pilot uygulama

---

## Kurulum ve Çalıştırma

Sistem üç parçadan oluşur ve bu sırayla başlatılır:

| Parça | Klasör | Adres | Ayrıntılı kurulum |
|---|---|---|---|
| Backend (API) | `backend/` | http://127.0.0.1:8000 (Swagger: `/docs`) | [backend/README.md](backend/README.md) |
| Dedektör (kamera + model) | `detector/` | http://127.0.0.1:8001 (canlı akış) | [detector/README.md](detector/README.md) |
| Frontend (panel) | `frontend/` | http://localhost:5173 | aşağıda |

Komutlar Windows PowerShell içindir. Her parça kendi terminalinde çalışır.

### Gereksinimler
- Python 3.12+
- Node.js 18+
- Git
- Model ağırlığı `best.pt` (repoda yok; ekip Drive'ında `BaretProjesi/training_runs/helmet_yolo11s_v1/weights/best.pt`)
- İsteğe bağlı: yelek modeli `vest.pt` (Drive'da `BaretProjesi/training_runs/vest_yolo11s_v1/weights/best.pt`;
  kullanımı [detector/README.md](detector/README.md) "Yelek" bölümünde)
- İsteğe bağlı: NVIDIA GPU (CUDA'lı PyTorch). Yoksa dedektör CPU'da, daha düşük FPS ile çalışır.
- İsteğe bağlı: Google AI Studio'dan **Gemini API anahtarı** (asistan ve olay analizi için; yoksa bu iki özellik kapalıdır)

### Hızlı başlangıç

**1. Anahtarları üretin.** Aşağıdaki komutu iki kez çalıştırıp iki farklı değer alın:
bir `JWT_SECRET_KEY`, bir de dedektörün backend'e olay gönderirken kullanacağı anahtar.

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

**2. Backend** (1. terminal):

```powershell
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

`backend\.env` içinde doldurun:

```ini
JWT_SECRET_KEY=<1. anahtar>
INTERNAL_API_KEY=<2. anahtar>
DETECTOR_STREAM_URL=http://127.0.0.1:8001
GEMINI_API_KEY=<varsa Gemini anahtarı>
```

```powershell
alembic upgrade head
python -m app.scripts.seed        # 3 kamera, bölgeler, örnek olaylar, demo kullanıcılar
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Demo kullanıcılar: `admin / admin1234`, `operator / operator1234` (yalnızca geliştirme için).
Kendi admin hesabınız için: `python -m app.scripts.create_admin --username admin`.

**3. Dedektör** (2. terminal):

```powershell
cd detector
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
mkdir weights                      # best.pt dosyasını bu klasöre koyun
copy config.example.yaml config.yaml
```

`detector\config.yaml` içinde:

- `cameras`: her `camera_id` backend'de kayıtlı olmalı (seed ile 1, 2, 3 gelir), `source` bir video dosyası,
  RTSP adresi ya da webcam için `"0"` (tırnaklı) olabilir.
- `sink` bölümünde `type: http`, `url: http://127.0.0.1:8000/api/internal/events`, `api_key: ${BARET_API_KEY}`.
- Panelde canlı görüntü için `stream.enabled: true`.

```powershell
$env:BARET_API_KEY = "<2. anahtar>"   # backend .env'deki INTERNAL_API_KEY ile aynı
python -m baret_detector --config config.yaml
```

İsteğe bağlı: `--show` ile her kamera için kutuların çizildiği bir pencere açılır.

**4. Frontend** (3. terminal):

```powershell
cd frontend
npm install
copy .env.example .env.local
```

`frontend\.env.local` içinde `VITE_USE_MOCK=false` yapın (`true` olursa backend olmadan sahte verilerle çalışır), sonra:

```powershell
npm run dev
```

Tarayıcıda http://localhost:5173 adresini açın ve demo kullanıcıyla giriş yapın.
Backend CORS ayarı yalnızca bu adrese izin verir.

### Çalıştığını kontrol etme

- http://127.0.0.1:8000/health → backend ayakta
- http://127.0.0.1:8001/health → dedektörün kamera listesi, FPS ve gönderilen olay sayısı
- Panelde **Canlı izleme**: kameralar kutulu görüntüyle gelir; baretsiz kişi kesinleşince olay
  **Olaylar** sayfasına ve sağ üstteki bildirime düşer.

### Sık karşılaşılan sorunlar

- **Her istek ~2 sn gecikiyor:** Windows'ta adreslerde `localhost` yerine `127.0.0.1` yazın
  (dedektörün `sink.url` ve backend'in `DETECTOR_STREAM_URL` ayarları).
- **Dedektör olayı `401` ile reddediliyor:** `BARET_API_KEY` ile `INTERNAL_API_KEY` aynı değil.
- **Dedektör olayı `422` ile reddediliyor:** dedektördeki `camera_id` backend'de kayıtlı ya da aktif değil.
- **Panelde kamera görüntüsü yok:** dedektörde `stream.enabled: true` değil, ya da dedektör çalışmıyor.
  Dedektörde `stream.api_key` kullandıysanız aynı değer backend'de `DETECTOR_STREAM_KEY` olmalı.
- **Asistan "kullanılamıyor" diyor:** backend `.env`'de `GEMINI_API_KEY` boş, ya da Gemini o an yanıt vermiyor.
- **Backend açılmıyor (`JWT_SECRET_KEY` hatası):** `.env` yok, ya da anahtar 32 karakterden kısa.

### Testler

Her biri kendi klasöründe ve (Python için) kendi sanal ortamı açıkken:

| Klasör | Komut |
|---|---|
| `backend` | `pip install -r requirements-dev.txt` sonra `pytest` |
| `detector` | `pip install pytest` sonra `python -m pytest tests` |
| `frontend` | `npm run lint` ve `npm run build` |

### Tarayıcı Notu
- **Sesli komut (STT):** Web Speech API kullanır. En iyi uyum için **Google Chrome** veya **Microsoft Edge** önerilir. Desteklemeyen tarayıcılarda (ör. Firefox) mikrofon düğmesi gizlenir, metin girişi kullanılır. Chrome ses tanıma için internet bağlantısı ister.
- **Sesli yanıt (TTS):** Piper Türkçe sesi tarayıcıda çalışır. Ses modeli (~63 MB) ilk kullanımda indirilir ve tarayıcıda saklanır; sonraki açılışlarda yeniden inmez. Model indirilemezse (ör. internet yok) tarayıcının yerleşik sesi kullanılır. Sesli yanıt asistan panelinden kapatılabilir.

---

## Riskler ve B Planları

| Risk | B Planı |
|---|---|
| Işık / açı koşullarında düşük model doğruluğu | Hazır pretrained ağırlıklar, Roboflow ile veri seti çeşitliliğinin artırılması |
| Video işleme + LLM sorgularında gecikme | Frame skipping, asenkron kuyruklar |
| Tarayıcıda ses tanıma kısıtlaması | Metin tabanlı komut girişi (fallback) |
| Piper ses modeli inemez (internet yok) | Tarayıcının yerleşik sesi (`speechSynthesis`) |

---

## Kaynaklar

- [Ultralytics YOLO Dokümantasyonu](https://docs.ultralytics.com/)
- [FastAPI Dokümantasyonu](https://fastapi.tiangolo.com/tutorial/)
- [Google AI Studio & Gemini API](https://ai.google.dev/docs)
- [React Dokümantasyonu](https://react.dev/learn)
- [Roboflow Blog](https://blog.roboflow.com/)
- Papers with Code (video anomali tespiti makaleleri)
- [Piper TTS](https://github.com/rhasspy/piper) ve tarayıcı paketi [`@mintplex-labs/piper-tts-web`](https://www.npmjs.com/package/@mintplex-labs/piper-tts-web)

### Ses lisansı

Sesli asistanın Türkçe sesi Piper `tr_TR-dfki-medium` modelidir. Model, DFKI'nin
[MaryTTS `dfki-ot-data`](https://github.com/marytts/dfki-ot-data/) veri setiyle eğitilmiştir ve
[CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) lisanslıdır: ticari
kullanılamaz, kaynak gösterilmelidir, türevler aynı lisansla paylaşılır.

---

## Yapay Zekâ Araç Kullanımı

Geliştirme sürecinde verimlilik amacıyla yapay zekâ araçlarından yararlanılmaktadır:
- **Kod geliştirme:** GitHub Copilot / Gemini Code Assist (FastAPI iskeletleri, React bileşenleri)
- **Dokümantasyon:** Rapor yazımında dilbilgisi denetimi ve akademik dil iyileştirmesi
- **Prompt mühendisliği:** Çoklu ajan sistem promptlarının optimize edilmesi