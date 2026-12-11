# Backend

## Kurulum
```powershell
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

`.env` içindeki `JWT_SECRET_KEY` zorunludur (en az 32 karakter); yoksa uygulama ve Alembic açılmaz.
Rastgele bir anahtar üretip `.env`'e yazın:
```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Tabloları oluşturun, sonra ilk admin kullanıcısını ekleyin (parola iki kez sorulur, en az 8 karakter):
```powershell
alembic upgrade head
python -m app.scripts.create_admin --username admin
```

Geliştirme verisi (3 kamera, bölgeler, 50 olay; demo girişleri `admin / admin1234`, `operator / operator1234`).
Tekrar çalıştırılınca veriyi çoğaltmaz, var olan kullanıcıların parolasına dokunmaz:
```powershell
python -m app.scripts.seed
```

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
# alembic/versions/ altındaki dosyayı gözden geçir, sonra:
alembic upgrade head
```

Hangi migration'da olduğunu görmek için: `alembic current`

## Çalıştırma
```powershell
uvicorn app.main:app --reload
```
API dokümantasyonu: http://127.0.0.1:8000/docs

Korumalı uçları Swagger'da denemek için sağ üstteki **Authorize** düğmesine kullanıcı adı ve parolayı girin.
Liste uçları giriş yapmış herkese, yazma uçları ve kullanıcı listesi yalnızca admin'e açıktır.

## Testler
Test paketleri çalışma ortamı için gerekmez; ayrı dosyadadır:
```powershell
pip install -r requirements-dev.txt
pytest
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

## Bağımlılık güvenlik kontrolü
`pip-audit` geliştirme bağımlılıklarındadır (`pip install -r requirements-dev.txt`). Çalışma ortamı bağımlılıklarını taramak için:
```powershell
pip-audit -r requirements.txt
```
