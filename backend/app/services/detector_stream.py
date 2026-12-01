"""Dedektörün canlı MJPEG akışını panele aktarma (`GET /api/cameras/{id}/stream`).

Kamera yalnızca dedektörde çözülür; backend kullanıcıyı doğrular, dedektörün
`GET /stream/{camera_id}` akışını `X-API-Key` ile açar ve gövdeyi aynen aktarır.
Her izleyici dedektöre ayrı bir bağlantı açar; dedektör kareyi kamera başına bir kez kodlar.
"""

import logging
from collections.abc import AsyncIterator

import anyio
import httpx
from fastapi import HTTPException, status
from starlette.responses import StreamingResponse
from starlette.types import Receive, Scope, Send

from app.core.config import settings

log = logging.getLogger(__name__)

UPSTREAM_TIMEOUT = httpx.Timeout(connect=5.0, read=30.0, write=5.0, pool=5.0)
"""Okuma zaman aşımı: dedektör 30 sn kare göndermezse (kamera takıldı) akış biter."""

DEFAULT_CONTENT_TYPE = "application/octet-stream"


def detector_client() -> httpx.AsyncClient:
    """Dedektöre bağlanan istemci. Testler sahte upstream için bunu değiştirir."""
    return httpx.AsyncClient(timeout=UPSTREAM_TIMEOUT)


async def _close_upstream(
    client: httpx.AsyncClient, upstream: httpx.Response | None = None
) -> None:
    """Upstream yanıtını ve istemciyi kapatır; iptal edilmiş görevde de tamamlanır."""
    with anyio.CancelScope(shield=True):
        if upstream is not None:
            await upstream.aclose()
        await client.aclose()


class UpstreamStreamingResponse(StreamingResponse):
    """Upstream gövdesini aynen aktarır; yanıt nasıl biterse bitsin upstream'i kapatır.

    Akış normal biterse, istemci ayrılırsa (`ClientDisconnect`) ya da görev iptal edilirse
    `__call__`'un `finally` bloğu çalışır ve dedektör bağlantısı kapanır.
    """

    def __init__(self, upstream: httpx.Response, client: httpx.AsyncClient) -> None:
        self.upstream = upstream
        self.client = client
        super().__init__(
            self._relay(),
            media_type=upstream.headers.get("content-type", DEFAULT_CONTENT_TYPE),
            headers={"Cache-Control": "no-store"},
        )

    async def _relay(self) -> AsyncIterator[bytes]:
        try:
            async for chunk in self.upstream.aiter_raw():
                yield chunk
        except httpx.HTTPError:
            log.info("Dedektör akışı kesildi (zaman aşımı ya da bağlantı koptu)")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            with anyio.CancelScope(shield=True):
                await self.body_iterator.aclose()
            await _close_upstream(self.client, self.upstream)


def _upstream_error(camera_id: int, status_code: int) -> HTTPException:
    """Dedektörün 200 dışı yanıtını panele uygun hataya çevirir."""
    if status_code == status.HTTP_503_SERVICE_UNAVAILABLE:
        return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Kamera akışı şu anda yok")
    if status_code == status.HTTP_404_NOT_FOUND:
        return HTTPException(status.HTTP_404_NOT_FOUND, "Kamera dedektörde çalışmıyor")
    log.warning("Dedektör akışı beklenmeyen yanıt verdi: kamera=%s durum=%s", camera_id, status_code)
    return HTTPException(status.HTTP_502_BAD_GATEWAY, "Dedektör akışı açılamadı")


async def open_camera_stream(camera_id: int) -> UpstreamStreamingResponse:
    """Dedektörün akışını açar ve aktaran yanıtı döner.

    `DETECTOR_STREAM_URL` boşsa, dedektöre bağlanılamazsa ya da dedektör 503 dönerse 503;
    dedektör kamerayı tanımıyorsa 404; başka bir yanıt 502.
    """
    base = settings.detector_stream_url.strip().rstrip("/")
    if not base:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Canlı akış kapalı: DETECTOR_STREAM_URL ayarlı değil",
        )
    headers = {"X-API-Key": settings.detector_stream_key} if settings.detector_stream_key else {}
    client = detector_client()
    try:
        request = client.build_request("GET", f"{base}/stream/{camera_id}", headers=headers)
        upstream = await client.send(request, stream=True)
    except (httpx.HTTPError, httpx.InvalidURL):
        await _close_upstream(client)
        log.warning("Dedektör akışına bağlanılamadı: kamera=%s", camera_id, exc_info=True)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Dedektöre ulaşılamıyor")
    except BaseException:
        await _close_upstream(client)
        raise

    if upstream.status_code != status.HTTP_200_OK:
        await _close_upstream(client, upstream)
        raise _upstream_error(camera_id, upstream.status_code)
    return UpstreamStreamingResponse(upstream, client)
