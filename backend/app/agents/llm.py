"""Model sağlayıcılarını (Gemini, yedek olarak Groq) tek bir çağrıda birleştirir.

`ask` sırayla şu denemeleri yapar: ana Gemini modeli, (anahtar varsa) Groq, sonra yedek Gemini
modelleri. Bir deneme yoğunluk, zaman aşımı ya da hata ile bitince sıradakine geçilir; araçlar
yalnızca okuduğu için aynı soruyu baştan sormak güvenlidir. Hepsi başarısız olursa son hata
fırlatılır.

Tüm denemeler tek bir süre bütçesini (`Deadline`) paylaşır; her istek kalan süreyle sınırlanır.
Böylece uç 504 döndükten sonra arka planda çalışan thread'ler birikmez.

API anahtarları yalnızca `settings`'tedir; hiçbir yanıta ya da loga yazılmaz.
"""

import logging
import time
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import settings

log = logging.getLogger(__name__)

# Bundan az süre kaldıysa yeni istek başlatılmaz
MIN_REQUEST_SECONDS = 0.5

# Hata veren (sağlayıcı, model) çifti bu süreye kadar atlanır; başarıyla yanıt verirse listeden çıkar
_cooldown: dict[tuple[str, str], float] = {}


def reset_cooldowns() -> None:
    _cooldown.clear()


def _cooling(attempt: tuple[str, str]) -> bool:
    until = _cooldown.get(attempt)
    return until is not None and time.monotonic() < until


class LLMError(Exception):
    """Model cevap üretemedi. Mesaj kullanıcıya gitmez, yalnızca loglanır."""


class LLMTimeout(LLMError):
    """Süre bütçesi ya da tek bir istek süresi doldu."""


@dataclass
class ChatResult:
    text: str
    actions: list[dict[str, Any]] = field(default_factory=list)


class Deadline:
    """Bir asistan çağrısının toplam süre bütçesi (monoton saat)."""

    def __init__(self, seconds: float) -> None:
        self.end = time.monotonic() + seconds

    def remaining(self) -> float:
        return self.end - time.monotonic()

    def request_timeout(self) -> float:
        """Sıradaki isteğin süresi: kalan süre ile istek başına üst sınırdan küçüğü."""
        left = self.remaining()
        if left < MIN_REQUEST_SECONDS:
            raise LLMTimeout("süre bütçesi doldu")
        return min(left, settings.assistant_request_timeout_seconds)


def new_deadline() -> Deadline:
    """Uç, `assistant_timeout_seconds`'ta 504 döner; biz biraz önce bitirmeye çalışırız."""
    return Deadline(settings.assistant_timeout_seconds * 0.95)


def fallback_models() -> list[str]:
    names = [m.strip() for m in settings.gemini_fallback_models.split(",")]
    return [m for m in names if m and m != settings.gemini_model]


def attempts() -> list[tuple[str, str]]:
    """Denenecek (sağlayıcı, model) sırası; anahtarı olmayan sağlayıcı atlanır.

    Yakın zamanda hata veren çiftler sona kalmak yerine atlanır; hepsi beklemedeyse tam liste
    döner (hiç denememek yerine yine de denemek daha iyidir).
    """
    chain: list[tuple[str, str]] = []
    if settings.gemini_api_key:
        chain.append(("gemini", settings.gemini_model))
    if settings.groq_api_key:
        chain.append(("groq", settings.groq_model))
    if settings.gemini_api_key:
        chain.extend(("gemini", model) for model in fallback_models())
    ready = [attempt for attempt in chain if not _cooling(attempt)]
    return ready or chain


def configured() -> bool:
    return bool(settings.gemini_api_key or settings.groq_api_key)


def ask(
    db: Session, system: str, query: str, deadline: Deadline, *, tools: bool = True
) -> ChatResult:
    """Soruyu sağlayıcı sırasıyla dener. `tools=False` ise araç tanımı gönderilmez."""
    # İçe aktarma burada: sağlayıcı modülleri bu dosyadaki hata sınıflarını kullanır
    from app.agents import gemini, groq

    callers = {"gemini": gemini.run, "groq": groq.run}
    chain = attempts()
    if not chain:
        raise LLMError("hiçbir sağlayıcı yapılandırılmamış")
    last: LLMError | None = None
    for provider, model in chain:
        try:
            result = callers[provider](db, model, system, query, deadline, tools=tools)
        except LLMTimeout as exc:
            last = exc
            _cool_down((provider, model))
            if deadline.remaining() < MIN_REQUEST_SECONDS:
                break
        except LLMError as exc:
            last = exc
            _cool_down((provider, model))
        else:
            _cooldown.pop((provider, model), None)
            return result
        log.info("Deneme başarısız, sıradakine geçiliyor: %s %s", provider, model)
    assert last is not None  # zincir en az bir deneme içerir
    raise last


def _cool_down(attempt: tuple[str, str]) -> None:
    seconds = settings.assistant_provider_cooldown_seconds
    if seconds > 0:
        _cooldown[attempt] = time.monotonic() + seconds
