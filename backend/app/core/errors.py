"""Yakalanmayan hataları CORS başlığı taşıyan bir 500 yanıtına çeviren ara katman.

Starlette yakalanmayan hatayı en dıştaki `ServerErrorMiddleware`'de 500'e çevirir; bu katman
`CORSMiddleware`'in dışında kaldığı için yanıtta CORS başlığı olmaz ve tarayıcı ön yüze
"Sunucuya ulaşılamadı" gösterir. Bu ara katman CORS'un içinde çalışır; böylece 500 yanıtı da
CORS başlığı alır. Bunun için `main.py`'de `CORSMiddleware`'den önce eklenmelidir: en son
eklenen ara katman en dışta çalışır.

`HTTPException` ve doğrulama hataları (401/403/404/409/422/503/504) FastAPI'nin kendi
işleyicisinde yanıta çevrilir, buraya ulaşmaz. WebSocket bağlantılarına dokunulmaz.
"""

import logging
import traceback

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

log = logging.getLogger(__name__)

DETAIL = "Beklenmeyen sunucu hatası"


class UnhandledErrorMiddleware:
    """HTTP isteğinde yakalanmayan exception'ı `{"detail": DETAIL}` ile 500'e çevirir.

    İstemciye exception metni gitmez. Loga yalnızca exception türü ve traceback çerçeveleri
    yazılır; metin yazılmaz (anahtar ya da kullanıcı sorusu içerebilir). Yanıt başlamışsa
    hata yeniden fırlatılır: yarım kalan yanıtın üstüne yenisi yazılamaz.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        started = False

        async def tracking_send(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, receive, tracking_send)
        except Exception as exc:
            frames = "".join(traceback.format_tb(exc.__traceback__))
            log.error("Yakalanmayan hata: %s\n%s", type(exc).__name__, frames)
            if started:
                raise
            response = JSONResponse({"detail": DETAIL}, status_code=500)
            await response(scope, receive, send)
