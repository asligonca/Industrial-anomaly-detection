"""Asistan ve olay analizi: uçların çağırdığı iki fonksiyon.

İmzalar, dönüş biçimleri ve hata davranışı uçlarla (`app/services/assistant.py`) olan
sözleşmedir. Model çağrıları `app/agents/llm.py` üzerinden yapılır: sağlayıcılar (Gemini, Groq,
OpenAI uyumlu) `LLM_PROVIDER_ORDER` sırasıyla, anahtarı olanlar denenir; yedek Gemini modelleri
en sonda. Hepsi tek süre bütçesini paylaşır. Ayrıntı: `docs/ASISTAN_AJANLARI.md`.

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
- **Ayarlar:** sağlayıcı anahtarları ve modelleri (`GEMINI_*`, `GROQ_*`, `OPENAI_*`),
  `LLM_PROVIDER_ORDER`, `settings.assistant_timeout_seconds`.
- **Hatalar:** hiçbir anahtar yoksa, sağlayıcılara ulaşılamazsa, kota dolarsa ya da modelin yanıtı
  kullanılamazsa `AssistantUnavailable` (uç 503). Gemini çağrısı süre aşımına uğrarsa
  `TimeoutError` (uç 504); SDK kendi zaman aşımı sınıfını atıyorsa çevrilmelidir. Yakalanmayan
  başka bir exception 500 olur. İstemciye exception metni gönderilmez, yalnızca loglanır;
  mesaja anahtar yazılmaz.
- **Süre sınırı:** uç `assistant_timeout_seconds` dolunca 504 döner, ama Python thread'i
  durdurulamaz. Süre Gemini istemcisine (araç döngüsünün toplamına) de verilmelidir; yoksa
  yanıtı artık kimsenin beklemediği çağrı arkada sürer ve sınırlı thread havuzunu doldurur.
- Dönüş değeri aşağıdaki biçime uymazsa uç 503 döner ve hiçbir şey kaydetmez.
"""

import logging
import re
import time
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.agents import llm, regulation
from app.agents.prompts import (
    COORDINATOR_PROMPT,
    NO_ANSWER_TEXT,
    REGULATION_PROMPT,
    SEVERITY_LABELS,
    TYPE_LABELS,
    assistant_prompt,
    with_current_time,
)
from app.agents.tools import run_tool
from app.models import AnomalyEvent, User

log = logging.getLogger(__name__)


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
    deadline = llm.new_deadline()
    regulations = regulation.load_all() if regulation.is_question(query) else ""
    result = _ask(db, assistant_prompt(regulations=regulations), query, deadline, tools=True)
    return {"answer": result.text or NO_ANSWER_TEXT, "actions": result.actions}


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
    if not llm.configured():
        raise AssistantUnavailable("Model anahtarı tanımlı değil")
    started = time.monotonic()
    deadline = llm.new_deadline()
    summary = run_tool(db, "get_event_summary", {"event_id": event.id})
    if "error" in summary:
        raise AssistantUnavailable("Olay özeti alınamadı")

    watcher = _step("watcher", watcher_text(summary))
    laws = regulation.load(summary["type"])
    regulation_step = _step(
        "regulation",
        _ask(
            db,
            with_current_time(REGULATION_PROMPT),
            regulation_query(summary, laws),
            deadline,
            tools=False,
        ).text,
    )
    coordinator = _step(
        "coordinator",
        _ask(
            db,
            with_current_time(COORDINATOR_PROMPT),
            coordinator_query(summary, watcher["text"], regulation_step["text"]),
            deadline,
            tools=False,
        ).text,
    )
    steps = [watcher, regulation_step, coordinator]
    return {"steps": steps, "total_ms": int((time.monotonic() - started) * 1000)}


def _ask(
    db: Session, system: str, query: str, deadline: llm.Deadline, *, tools: bool
) -> llm.ChatResult:
    """Model çağrısı; hataları uçların beklediği `TimeoutError` / `AssistantUnavailable`'a çevirir."""
    try:
        result = llm.ask(db, system, query, deadline, tools=tools)
        return llm.ChatResult(text=plain_text(result.text), actions=result.actions)
    except llm.LLMTimeout as exc:
        raise TimeoutError("Model zamanında yanıt vermedi") from exc
    except llm.LLMError as exc:
        raise AssistantUnavailable(str(exc)) from exc


def plain_text(text: str) -> str:
    """Markdown işaretlerini siler (`**kalın**`, `# başlık`, `` `kod` ``); arayüz düz metin gösterir
    ve sesli okuma "yıldız yıldız" demesin. Madde işaretli satırların `- `'i kalır."""
    text = re.sub(r"\*\*|__|`", "", text)
    text = re.sub(r"(?m)^\s*#{1,6}\s*", "", text)
    return text.strip()


def _step(agent: str, text: str) -> dict[str, Any]:
    """Bir analiz adımı; boş metin kabul edilmez (uç 503 döndürürdü, burada nedenini logla)."""
    text = text.strip()
    if not text:
        log.warning("Analiz adımı boş metin döndürdü: %s", agent)
        raise AssistantUnavailable("Model boş yanıt verdi")
    return {"agent": agent, "at": datetime.now(UTC), "text": text}


def _local_time(iso: str | None) -> str:
    if not iso:
        return "bilinmiyor"
    return datetime.fromisoformat(iso).strftime("%d.%m.%Y %H:%M")


def watcher_text(summary: dict[str, Any]) -> str:
    """Gözcü adımı: dedektörün gözlemi, olay verisinden üretilir (model gerekmez)."""
    place = summary["camera"]
    if summary.get("area"):
        place += f" ({summary['area']})"
    parts = [
        f"{summary['code']}: {_local_time(summary.get('created_at_local'))} sırasında {place} "
        f"kamerasında {TYPE_LABELS.get(summary['type'], summary['type'])} tespit edildi.",
        f"Güven %{round(summary['confidence'] * 100)}, "
        f"ciddiyet {SEVERITY_LABELS.get(summary['severity'], summary['severity'])}.",
    ]
    if summary.get("zone"):
        parts.append(f"Bölge: {summary['zone']}.")
    return " ".join(parts)


def _event_block(summary: dict[str, Any]) -> str:
    return (
        f"Olay: {summary['code']}\n"
        f"Tür: {TYPE_LABELS.get(summary['type'], summary['type'])}\n"
        f"Ciddiyet: {SEVERITY_LABELS.get(summary['severity'], summary['severity'])}\n"
        f"Kamera: {summary['camera']} / alan: {summary.get('area') or '-'}\n"
        f"Bölge: {summary.get('zone') or '-'}\n"
        f"Zaman (İstanbul): {_local_time(summary.get('created_at_local'))}\n"
        f"Durum: {summary['status']}"
    )


def regulation_query(summary: dict[str, Any], laws: str) -> str:
    texts = laws or "(Bu olay türü için mevzuat metni tanımlı değil.)"
    return f"{_event_block(summary)}\n\nMevzuat metinleri:\n{texts}"


def coordinator_query(summary: dict[str, Any], watcher: str, regulation_text: str) -> str:
    return (
        f"{_event_block(summary)}\n\nGözcü: {watcher}\n\nİSG Mevzuat: {regulation_text}"
    )
