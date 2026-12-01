import logging
from datetime import UTC, datetime
from typing import Annotated

import anyio
from fastapi import APIRouter, HTTPException, Query, WebSocket, WebSocketDisconnect, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.api.deps import DbSession, user_from_token
from app.core.security import InvalidTokenError, decode_access_claims
from app.services.alarms import AlarmSubscriber, alarm_broadcaster

log = logging.getLogger(__name__)

router = APIRouter(tags=["alarms"])

CLOSE_TIMEOUT_SECONDS = 2.0
"""Kapatma çerçevesi bu sürede gönderilemezse (istemci okumuyor) bağlantı bırakılır."""

UNAUTHORIZED_REASON = "Oturum geçersiz ya da süresi dolmuş"
OVERFLOW_REASON = "İstemci mesajlara yetişemiyor; yeniden bağlanın"


def authenticate(db: Session, token: str | None) -> datetime | None:
    """Token'ı ve kullanıcıyı doğrular; geçerliyse token'ın bitiş zamanını, değilse `None` döner.

    Oturum hemen kapatılır: açık WebSocket'ler bağlantı süresince DB bağlantısı tutmasın.
    """
    try:
        user_from_token(db, token)
        return decode_access_claims(token or "").expires_at
    except (HTTPException, InvalidTokenError):
        return None
    finally:
        db.close()


async def _close(websocket: WebSocket, code: int, reason: str) -> None:
    """Bağlantıyı verilen kodla kapatır; istemci okumuyorsa ya da gitmişse beklemez."""
    with anyio.move_on_after(CLOSE_TIMEOUT_SECONDS):
        try:
            await websocket.close(code=code, reason=reason)
        except (RuntimeError, OSError, WebSocketDisconnect):
            log.debug("Alarm bağlantısı kapatılırken istemci yoktu")


async def _send_messages(websocket: WebSocket, subscriber: AlarmSubscriber) -> None:
    """Abonenin kuyruğundaki mesajları sırayla istemciye gönderir; istemci giderse döner."""
    try:
        while True:
            message = await subscriber.queue.get()
            await websocket.send_json(message)
    except (WebSocketDisconnect, RuntimeError):
        return


async def _wait_disconnect(websocket: WebSocket) -> None:
    """İstemciden gelenleri okuyup atar; bağlantı kapanınca döner."""
    while True:
        message = await websocket.receive()
        if message["type"] == "websocket.disconnect":
            return


async def _serve(
    websocket: WebSocket, subscriber: AlarmSubscriber, expires_at: datetime
) -> tuple[int, str] | None:
    """Bağlantı bitene kadar mesaj gönderir; sunucunun kapatması gerekiyorsa kodu döner.

    İlk biten bağlantıyı bitirir: istemci ayrılır ya da gönderim başarısız olur (`None`),
    kuyruk taşar (1013) ya da token'ın süresi dolar (1008). Görevler anyio task group'unda
    çalışır; sunucu kapanırken gelen iptal de doğru yayılır.
    """
    result: tuple[int, str] | None = (status.WS_1008_POLICY_VIOLATION, UNAUTHORIZED_REASON)
    remaining = max((expires_at - datetime.now(UTC)).total_seconds(), 0.0)

    with anyio.move_on_after(remaining):
        async with anyio.create_task_group() as group:

            async def finish_after(wait, outcome: tuple[int, str] | None) -> None:
                await wait()
                nonlocal result
                if not group.cancel_scope.cancel_called:
                    result = outcome
                    group.cancel_scope.cancel()

            group.start_soon(finish_after, lambda: _wait_disconnect(websocket), None)
            group.start_soon(finish_after, lambda: _send_messages(websocket, subscriber), None)
            group.start_soon(
                finish_after,
                subscriber.overflowed.wait,
                (status.WS_1013_TRY_AGAIN_LATER, OVERFLOW_REASON),
            )

    if result is not None and result[0] == status.WS_1013_TRY_AGAIN_LATER:
        log.warning("Alarm bağlantısı mesajlara yetişemedi, kapatılıyor (1013)")
    return result


@router.websocket("/ws/alarms")
async def alarms_socket(
    websocket: WebSocket,
    db: DbSession,
    token: Annotated[str | None, Query(description="JWT (tarayıcı WebSocket'te başlık gönderemez)")] = None,
):
    """Canlı alarm akışı: `WS /ws/alarms?token=<JWT>` (`/api` öneksiz).

    Mesaj: `{"type": "event.created" | "event.updated", "data": <EventRead>}`.
    `event.created` dedektörden yeni olay kaydedilince (201), `event.updated` olay durumu
    değişince gider; ikisi de commit'ten sonra. İstemciden gelen mesajlar okunup atılır.

    Kapanış kodları:
    - **1008**: token yok, geçersiz, kullanıcı yok ya da pasif; ya da bağlantı açıkken token'ın
      süresi doldu (`exp` anında kapatılır). Ön yüz bu kodda yeniden denemez.
    - **1013**: istemci mesajlara yetişemedi (kuyruk taştı). Ön yüz yeniden bağlanıp olayları
      yeniden çeker.

    Bağlantı kabul edildikten sonra kapatılır: kabulden önce kapatmak tarayıcıya HTTP 403 olarak
    gider ve ön yüz 1008 yerine 1006 görür. Bağlantı açıkken kullanıcının pasifleştirilmesi
    kontrol edilmez; bağlantı en geç token'ın süresi dolunca kapanır.
    """
    expires_at = await run_in_threadpool(authenticate, db, token)
    if expires_at is None:
        await websocket.accept()
        await _close(websocket, status.WS_1008_POLICY_VIOLATION, UNAUTHORIZED_REASON)
        return

    subscriber = alarm_broadcaster.subscribe()
    try:
        await websocket.accept()
        result = await _serve(websocket, subscriber, expires_at)
    finally:
        alarm_broadcaster.unsubscribe(subscriber)
    if result is not None:
        await _close(websocket, *result)
