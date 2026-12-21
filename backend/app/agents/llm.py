"""Model sağlayıcılarını (Gemini, Groq, OpenAI uyumlu) tek bir çağrıda birleştirir.

`ask` sağlayıcıları `LLM_PROVIDER_ORDER` sırasıyla dener (varsayılan: ana Gemini modeli, Groq,
OpenAI); anahtarı olmayan atlanır, yedek Gemini modelleri en sonda denenir. Bir deneme yoğunluk, zaman aşımı ya da hata ile bitince sıradakine geçilir; araçlar
yalnızca okuduğu için aynı soruyu baştan sormak güvenlidir. Hepsi başarısız olursa son hata
fırlatılır.

Tüm denemeler tek bir süre bütçesini (`Deadline`) paylaşır; her istek kalan süreyle sınırlanır.
Böylece uç 504 döndükten sonra arka planda çalışan thread'ler birikmez.

API anahtarları yalnızca `settings`'tedir; hiçbir yanıta ya da loga yazılmaz.
"""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from importlib import import_module
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import settings

log = logging.getLogger(__name__)

# Bundan az süre kaldıysa yeni istek başlatılmaz
MIN_REQUEST_SECONDS = 3.0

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
    chain = configured_providers()
    if settings.gemini_api_key:
        chain.extend(("gemini", model) for model in fallback_models())
    ready = [attempt for attempt in chain if not _cooling(attempt)]
    return ready or chain


# Sağlayıcı adı -> anahtarı / ana modeli (ayar her çağrıda okunur; testler değiştirebilir)
_keys: dict[str, Callable[[], str]] = {
    "gemini": lambda: settings.gemini_api_key,
    "groq": lambda: settings.groq_api_key,
    "openai": lambda: settings.openai_api_key,
}
_models: dict[str, Callable[[], str]] = {
    "gemini": lambda: settings.gemini_model,
    "groq": lambda: settings.groq_model,
    "openai": lambda: settings.openai_model,
}


def provider_order() -> list[str]:
    """`LLM_PROVIDER_ORDER`'daki bilinen sağlayıcılar, tekrarsız; listede olmayanlar sona eklenir.

    Yazım hatası ya da eksik ad yüzünden anahtarı olan bir sağlayıcı sessizce kapanmasın diye
    listede geçmeyen bilinen sağlayıcılar varsayılan sırayla sona eklenir.
    """
    names = [n.strip().lower() for n in settings.llm_provider_order.split(",")]
    order = [n for i, n in enumerate(names) if n in _keys and n not in names[:i]]
    return order + [n for n in _keys if n not in order]


def configured_providers() -> list[tuple[str, str]]:
    """Anahtarı olan sağlayıcılar ve ana modelleri, deneme sırasıyla (yedek Gemini modelleri hariç)."""
    return [(name, _models[name]()) for name in provider_order() if _keys[name]()]


def configured() -> bool:
    return any(key() for key in _keys.values())


def ask(
    db: Session, system: str, query: str, deadline: Deadline, *, tools: bool = True
) -> ChatResult:
    """Soruyu sağlayıcı sırasıyla dener. `tools=False` ise araç tanımı gönderilmez.

    Kalan süre `MIN_REQUEST_SECONDS`'tan azsa yeni deneme başlatılmaz, `LLMTimeout` fırlatılır:
    bu kadar kısa süreyle başlatılan istek yanıt gelmeden kesilir, bazı modeller de 400 döner.
    """
    chain = attempts()
    if not chain:
        raise LLMError("hiçbir sağlayıcı yapılandırılmamış")
    last: LLMError | None = None
    for provider, model in chain:
        if deadline.remaining() < MIN_REQUEST_SECONDS:
            raise LLMTimeout("süre bütçesi doldu") from last
        try:
            result = _caller(provider)(db, model, system, query, deadline, tools=tools)
        except LLMError as exc:
            last = exc
            _cool_down((provider, model))
        else:
            _cooldown.pop((provider, model), None)
            return result
        log.info("Deneme başarısız, sıradakine geçiliyor: %s %s", provider, model)
    assert last is not None  # zincir en az bir deneme içerir
    raise last


def _caller(provider: str) -> Callable[..., ChatResult]:
    """Sağlayıcının `run` fonksiyonu.

    Modül burada, yalnızca gerektiğinde içe aktarılır: sağlayıcı modülleri bu dosyadaki hata
    sınıflarını kullanır ve birinin paketi eksikse diğeri yine denenebilir.
    """
    try:
        module = import_module(f"app.agents.{provider}")
    except ImportError as exc:
        log.warning("Sağlayıcı modülü yüklenemedi: %s %s", provider, type(exc).__name__)
        raise LLMError(f"{provider} modülü yüklenemedi") from exc
    return module.run


def _cool_down(attempt: tuple[str, str]) -> None:
    seconds = settings.assistant_provider_cooldown_seconds
    if seconds > 0:
        _cooldown[attempt] = time.monotonic() + seconds
