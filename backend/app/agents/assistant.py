"""Gemini asistanı ve olay analizi: uçların çağırdığı iki fonksiyon.

Şu an ikisi de `AssistantUnavailable` fırlatan yer tutucudur; içlerini Emre yazacak. İmzalar,
dönüş biçimleri ve hata davranışı uçlarla (`app/services/assistant.py`) olan sözleşmedir.

Ortak kurallar:

- **Çalışma ortamı:** fonksiyon istekten ayrı bir thread'de, kendine ait bir `db` oturumuyla
  çağrılır; verilen `user` ve `event` bu oturuma bağlıdır. Oturumu kapatmak çağıranın işidir.
- **Veritabanı yalnızca okunur:** `add` / `commit` yapılmaz. `agent_logs` ve `event_analyses`
  kayıtlarını uçlar yazar.
- **Araçlar** `app.agents.tools.run_tool(db, ad, argümanlar)` ile çağrılır; araç fonksiyonları
  doğrudan çağrılmaz (argüman doğrulaması `run_tool`'da). Gemini function declaration'ları
  `TOOLS` içindeki `name`, `description` ve `input_model.model_json_schema(by_alias=True)`'den
  üretilir. Aracın döndürdüğü `{"error": ...}` modele geri verilir, exception değildir.
- **LLM'e görüntü değil metaveri** gider.
- **Ayarlar:** `settings.gemini_api_key`, `settings.gemini_model` (varsayılanı Emre
  değiştirebilir), `settings.assistant_timeout_seconds`.
- **Hatalar:** anahtar boşsa, Gemini'ye ulaşılamazsa, kota dolarsa ya da modelin yanıtı
  kullanılamazsa `AssistantUnavailable` (uç 503). Gemini çağrısı süre aşımına uğrarsa
  `TimeoutError` (uç 504); SDK kendi zaman aşımı sınıfını atıyorsa çevrilmelidir. Yakalanmayan
  başka bir exception 500 olur. İstemciye exception metni gönderilmez, yalnızca loglanır;
  mesaja anahtar yazılmaz.
- **Süre sınırı:** uç `assistant_timeout_seconds` dolunca 504 döner, ama Python thread'i
  durdurulamaz. Süre Gemini istemcisine (araç döngüsünün toplamına) de verilmelidir; yoksa
  yanıtı artık kimsenin beklemediği çağrı arkada sürer ve sınırlı thread havuzunu doldurur.
- Dönüş değeri aşağıdaki biçime uymazsa uç 503 döner ve hiçbir şey kaydetmez.
"""

from typing import Any

from sqlalchemy.orm import Session

from app.models import AnomalyEvent, User


class AssistantUnavailable(Exception):
    """Asistan ya da analiz şu anda yanıt üretemiyor; uçlar bunu 503'e çevirir."""


def answer_query(db: Session, user: User, query: str) -> dict[str, Any]:
    """Operatörün sorusunu yanıtlar.

    Girdi: `db` yalnızca okuma için oturum; `user` soran kullanıcı; `query` kırpılmış,
    1–500 karakter.

    Dönüş (iki anahtar da zorunlu)::

        {
            "answer": "OLY-014 incelemeye alınsın mı?",
            "actions": [{"type": "acknowledge_alarm", "event_id": 14}],
        }

    `answer` boş olamaz. `actions` yalnızca öneridir ve öneri yoksa `[]`'dir. Öğeleri
    `run_tool(db, "acknowledge_alarm", {"event_id": n})` sonucundaki `action` değerinden
    alınır; model metninden elle üretilmez. Araç `error` döndürdüyse öneri eklenmez.

    Hata: modül açıklamasındaki `AssistantUnavailable` / `TimeoutError`.
    """
    raise AssistantUnavailable("Asistan henüz uygulanmadı")


def analyze_event(db: Session, event: AnomalyEvent) -> dict[str, Any]:
    """Bir olayı Gözcü → İSG Mevzuat → Koordinatör sırasıyla yorumlar.

    Girdi: `db` yalnızca okuma için oturum; `event` analiz edilecek olay (ilişkileri bu
    oturumdan yüklenebilir). Detay için `run_tool(db, "get_event_summary", {"event_id": ...})`.

    Dönüş::

        {
            "steps": [
                {"agent": "watcher", "at": datetime.now(UTC), "text": "..."},
                {"agent": "regulation", "at": datetime.now(UTC), "text": "..."},
                {"agent": "coordinator", "at": datetime.now(UTC), "text": "..."},
            ],
            "total_ms": 1200,
        }

    `steps` en az bir adım içerir, hat sırasıyla. `agent`: `watcher` | `regulation` |
    `coordinator`. `at` adımın bittiği an: `datetime` ya da ISO 8601 metin; saat dilimsiz değer
    UTC sayılır. `text` boş olamaz. `total_ms` tüm adımların toplam süresi (tam sayı, >= 0).
    `event_id` döndürülmez, uç ekler.

    Sonuç olay başına bir kez kaydedilir ve sonraki isteklerde yeniden çağrılmaz. Aynı olay
    için eş zamanlı iki istek gelirse fonksiyon iki kez çağrılabilir; ilk kaydedilen kalır.

    Hata: modül açıklamasındaki `AssistantUnavailable` / `TimeoutError`; hiçbir şey kaydedilmez.
    """
    raise AssistantUnavailable("Olay analizi henüz uygulanmadı")
