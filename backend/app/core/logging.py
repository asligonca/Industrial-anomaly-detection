"""Log ayarları: erişim loglarında `?token=` değeri görünmez."""

import logging
import re

TOKEN_QUERY_RE = re.compile(r"([?&]token=)[^&\s\"]*", re.IGNORECASE)
MASK = "***"
ACCESS_LOGGER = "uvicorn.access"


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


def install_token_log_filter() -> None:
    """Filtreyi uvicorn erişim logger'ına bir kez ekler.

    Uvicorn log ayarını uygulamayı içe aktarmadan önce yaptığı için filtre korunur;
    `--log-config` ile özel bir yapılandırma verilirse filtrenin orada da tanımlanması gerekir.
    """
    logger = logging.getLogger(ACCESS_LOGGER)
    if not any(isinstance(f, TokenQueryFilter) for f in logger.filters):
        logger.addFilter(TokenQueryFilter())
