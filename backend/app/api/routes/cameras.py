from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import (
    AdminUser,
    CurrentUser,
    DbSession,
    PaginationParams,
    paginate,
    user_from_token,
)
from app.api.errors import FORBIDDEN_RESPONSE, UNAUTHORIZED_RESPONSE, body_field_error
from app.models import Camera
from app.models.enums import AuditAction, AuditTargetType
from app.schemas.camera import (
    MASK,
    CameraCreate,
    CameraListItem,
    CameraRead,
    CameraUpdate,
    camera_code,
    mask_stream_url,
)
from app.db.session import get_db
from app.schemas.common import Page
from app.services.agent_status import cached_detector_health
from app.services.audit import record_audit
from app.services.detector_stream import open_camera_stream

router = APIRouter(prefix="/cameras", tags=["cameras"], responses=UNAUTHORIZED_RESPONSE)


def _masked_url_error(value: str) -> HTTPException:
    return body_field_error(
        "stream_url",
        "Adres maskeli parola (***) içeriyor; gerçek parolayı girin",
        "masked_stream_url",
        value,
    )


def _online(camera: CameraListItem, states: dict[int, bool] | None) -> bool | None:
    if not camera.is_active:
        return False
    if states is None:
        return None
    return states.get(camera.id, False)


@router.get("", response_model=Page[CameraListItem], summary="Kameraları listele")
def list_cameras(db: DbSession, pagination: PaginationParams, _user: CurrentUser):
    """Aktif ve pasif bütün kameraları id sırasıyla döner. Giriş yapmış herkes görebilir.

    Her öğede `online`: kamera pasifse `false`; dedektör adresi yoksa ya da ulaşılamıyorsa `null`;
    aksi hâlde dedektörün `/health` yanıtındaki durum (orada olmayan kamera `false`). `/health`
    kısa zaman aşımıyla okunur ve birkaç saniye önbelleklenir; liste dedektör yüzünden yavaşlamaz.
    Sayfada aktif kamera yoksa dedektöre hiç gidilmez.
    """
    stmt = select(Camera).order_by(Camera.id)
    page = paginate(db, stmt, pagination, CameraListItem)
    health = cached_detector_health() if any(c.is_active for c in page.items) else None
    states = health.online_by_camera() if health is not None else None
    for camera in page.items:
        camera.online = _online(camera, states)
    return page


@router.post(
    "",
    response_model=CameraRead,
    status_code=status.HTTP_201_CREATED,
    summary="Kamera ekle",
    responses=FORBIDDEN_RESPONSE,
)
def create_camera(payload: CameraCreate, db: DbSession, admin: AdminUser):
    """Yeni kamera ekler (yalnızca admin). Yanıtta `code` üretilir ve `stream_url` maskelenir.

    `stream_url` içinde `***` varsa 422: maskeli bir adres kopyalanıp kaydedilemez.
    `checks` (`helmet`, `vest`) gönderilmezse `["helmet"]`; boş liste ya da bilinmeyen değer 422,
    tekrarlar atılır ve sıra sabit (`helmet`, `vest`) olur.
    """
    if MASK in payload.stream_url:
        raise _masked_url_error(payload.stream_url)
    camera = Camera(**payload.model_dump(mode="json"))
    db.add(camera)
    db.flush()
    record_audit(
        db,
        admin,
        AuditAction.camera_created,
        AuditTargetType.camera,
        camera.id,
        label=camera_code(camera.id),
    )
    db.commit()
    db.refresh(camera)
    return camera


@router.patch(
    "/{camera_id}",
    response_model=CameraRead,
    summary="Kamerayı güncelle",
    responses={**FORBIDDEN_RESPONSE, 404: {"description": "Kamera bulunamadı"}},
)
def update_camera(camera_id: int, payload: CameraUpdate, db: DbSession, admin: AdminUser):
    """Kamerayı kısmen günceller (yalnızca admin); aktif/pasif için `{is_active}` gönderilir.

    `stream_url` gönderilmezse ya da yanıttaki maskeli hâliyle aynı gelirse eski adres korunur.
    Başka bir değer `***` içeriyorsa 422. `checks` gönderilmezse değişmez; `null`, boş liste ya da
    bilinmeyen değer 422.

    Denetim kaydı yalnızca gerçek değişiklikte yazılır: `is_active` değişirse
    `camera.activated|deactivated`, başka bir alan değişirse `camera.updated` (ikisi birden olabilir).
    """
    camera = db.get(Camera, camera_id)
    if camera is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Kamera bulunamadı")
    changes = payload.model_dump(exclude_unset=True, mode="json")
    new_url = changes.get("stream_url")
    if new_url is not None:
        if new_url == mask_stream_url(camera.stream_url):
            del changes["stream_url"]
        elif MASK in new_url:
            raise _masked_url_error(new_url)
    changed = {field for field, value in changes.items() if getattr(camera, field) != value}
    for field in changed:
        setattr(camera, field, changes[field])
    label = camera_code(camera.id)
    if "is_active" in changed:
        action = AuditAction.camera_activated if camera.is_active else AuditAction.camera_deactivated
        record_audit(db, admin, action, AuditTargetType.camera, camera.id, label=label)
    if changed - {"is_active"}:
        record_audit(
            db, admin, AuditAction.camera_updated, AuditTargetType.camera, camera.id, label=label
        )
    db.commit()
    db.refresh(camera)
    return camera


def get_streamable_camera(
    camera_id: int,
    db: Annotated[Session, Depends(get_db, scope="function")],
    token: Annotated[
        str | None,
        Query(description="JWT; `<img>` başlık gönderemediği için sorgu parametresiyle"),
    ] = None,
) -> int:
    """Kullanıcıyı `?token=` ile doğrular (401), kamera yoksa ya da pasifse 404.

    Oturum `scope="function"` ile uç fonksiyonu dönünce kapanır: akış sürerken DB bağlantısı
    tutulmaz.
    """
    user_from_token(db, token)
    camera = db.get(Camera, camera_id)
    if camera is None or not camera.is_active:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Kamera bulunamadı")
    return camera.id


@router.get(
    "/{camera_id}/stream",
    response_class=StreamingResponse,
    summary="Canlı kamera akışı (MJPEG)",
    responses={
        200: {
            "content": {"multipart/x-mixed-replace": {}},
            "description": "Dedektörün kutuları çizilmiş MJPEG akışı, aynen aktarılır",
        },
        404: {"description": "Kamera yok, pasif ya da dedektörde çalışmıyor"},
        502: {"description": "Dedektör beklenmeyen bir yanıt verdi"},
        503: {"description": "Dedektöre ulaşılamıyor, kamera akışı yok ya da akış ayarlı değil"},
    },
)
async def stream_camera(active_camera_id: Annotated[int, Depends(get_streamable_camera)]):
    """Dedektörün `GET /stream/{id}` akışını panele aktarır; `<img src>` ile doğrudan oynar.

    Token `?token=` ile gelir (erişim logunda maskelenir); giriş yapmış herkes izleyebilir.
    Backend dedektöre `DETECTOR_STREAM_URL` adresinden `DETECTOR_STREAM_KEY` (`X-API-Key`) ile
    bağlanır ve gövdeyi aynı `Content-Type` ile aktarır. İzleyici ayrılınca dedektör bağlantısı
    kapanır. Uç akış için `async`; DB işi senkron bağımlılıkta yapılır.
    """
    return await open_camera_stream(active_camera_id)
