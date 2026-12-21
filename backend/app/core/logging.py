"""Log ayarları: erişim ve WebSocket bağlantı loglarında `?token=` değeri görünmez."""

import logging
import re

from app.core.config import settings

TOKEN_QUERY_RE = re.compile(r"([?&]token=)[^&\s\"]*", re.IGNORECASE)
MASK = "***"
ACCESS_LOGGER = "uvicorn.access"
ERROR_LOGGER = "uvicorn.error"
MASKED_LOGGERS = (ACCESS_LOGGER, ERROR_LOGGER)


def mask_token_query(text: str) -> str:
    """`/api/events/1/snapshot?token=eyJ...&x=1` → `/api/events/1/snapshot?token=***&x=1`."""
    return TOKEN_QUERY_RE.sub(rf"\g<1>{MASK}", text)


class TokenQueryFilter(logging.Filter):
    """Log kaydının mesajında ve argümanlarında `token` sorgu değerini maskeler.

    Uvicorn erişim logu yolu argüman olarak verir (`'%s - "%s %s HTTP/%s" %d'`), bu yüzden
    argümanlar da tek tek temizlenir.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = mask_token_query(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(
                mask_token_query(arg) if isinstance(arg, str) else arg for arg in record.args
            )
        return True


def configured_secrets() -> list[str]:
    """Ayarlardaki gizli değerler: JWT imza anahtarı, internal, dedektör, Gemini ve Groq anahtarları."""
    values = (
        settings.jwt_secret_key,
        settings.internal_api_key,
        settings.detector_stream_key,
        settings.gemini_api_key,
        settings.groq_api_key,
        settings.openai_api_key,
    )
    return [value for value in values if value.strip()]


def safe_exception_message(exc: BaseException, *sensitive: str) -> str:
    """Exception metnini loga yazılabilir hâle getirir.

    Metin ayarlardaki bir gizli değeri ya da `sensitive` ile verilen bir değeri (ör. kullanıcının
    sorusu) içeriyorsa metin atılır, yalnızca exception türü döner. Değerin bir kısmını maskelemek
    yerine metnin tamamı atılır: kısa bir değer metnin başka yerlerini de bozabilirdi.
    """
    text = str(exc)
    values = [*configured_secrets(), *(value for value in sensitive if value)]
    if any(value in text for value in values):
        return f"{type(exc).__name__} (mesaj gizli bilgi içerdiği için yazılmadı)"
    return text


def install_token_log_filter() -> None:
    """Filtreyi uvicorn erişim ve hata logger'larına bir kez ekler.

    Uvicorn WebSocket bağlantı satırını (`"WebSocket /ws/alarms?token=..." [accepted]`)
    `uvicorn.error` logger'ına yazar; bu yüzden filtre orada da gerekir.
    Uvicorn log ayarını uygulamayı içe aktarmadan önce yaptığı için filtre korunur;
    `--log-config` ile özel bir yapılandırma verilirse filtrenin orada da tanımlanması gerekir.
    """
    for name in MASKED_LOGGERS:
        logger = logging.getLogger(name)
        if not any(isinstance(f, TokenQueryFilter) for f in logger.filters):
            logger.addFilter(TokenQueryFilter())
