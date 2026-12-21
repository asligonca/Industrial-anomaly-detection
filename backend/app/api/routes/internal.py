from typing import Annotated

from fastapi import APIRouter, File, Form, Response, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.api.deps import DbSession, InternalKey
from app.models import AnomalyEvent, Camera, Zone
from app.schemas.camera import InternalCameraRead, InternalZoneRead
from app.schemas.event import EventRead
from app.services.alarms import alarm_broadcaster
from app.services.ingest import ingest_event, parse_event_data

router = APIRouter(
    prefix="/internal",
    tags=["internal"],
    dependencies=[InternalKey],
    responses={
        401: {"description": "`X-API-Key` eksik ya da geçersiz"},
        503: {"description": "Sunucuda `INTERNAL_API_KEY` ayarlı değil"},
    },
)

DATA_DESCRIPTION = (
    "Olay JSON'u: `camera_id`, `type`, `confidence`, `bbox` [x1, y1, x2, y2] 0–1, `track_id`?, "
    "`model_version`, `timestamp` (saat dilimli), `zone_id`?, `event_id` (UUID)"
)


@router.post(
    "/events",
    response_model=EventRead,
    status_code=status.HTTP_201_CREATED,
    summary="Dedektörden olay al",
    responses={
        200: {"description": "Olay zaten var (aynı `event_id` ya da bastırma); mevcut olay döner"},
        413: {"description": "Görüntü 5 MB'tan büyük"},
        422: {"description": "Geçersiz veri, bilinmeyen tür, kamera/bölge ya da JPEG olmayan görüntü"},
    },
)
def receive_event(
    db: DbSession,
    response: Response,
    data: Annotated[str, Form(description=DATA_DESCRIPTION)],
    snapshot: Annotated[
        UploadFile | None, File(description="İsteğe bağlı JPEG kare, en fazla 5 MB")
    ] = None,
):
    """Dedektörün kesinleşen ihlali bildirdiği uç (`multipart/form-data`, başlık `X-API-Key`).

    - Yeni olay **201**. `severity` türden doldurulur; `created_at` = `timestamp`, ancak sunucu
      saatinden 60 sn'den fazla ilerideyse sunucu saati.
    - Aynı `event_id` daha önce geldiyse yeni kayıt açılmaz: **200** + mevcut olay.
    - Aynı `camera_id` + `track_id` + `type` son `DUPLICATE_WINDOW_SECONDS` içinde varsa **200** +
      mevcut olay (`track_id` null ise bastırma yok).
    - Kamera yok ya da pasif, bölge başka kameranın, tür bilinmiyor → **422**.
    - Görüntü `MEDIA_DIR/snapshots/` altına yazılır; yazılamazsa olay görüntüsüz kaydedilir.
    - Yalnızca yeni olayda (201), commit'ten sonra `WS /ws/alarms`'a `event.created` gider;
      tekrar ve bastırmada (200) mesaj gitmez.
    """
    payload = parse_event_data(data)
    event, created = ingest_event(db, payload, snapshot)
    if not created:
        response.status_code = status.HTTP_200_OK
    loaded = db.scalar(
        select(AnomalyEvent)
        .where(AnomalyEvent.id == event.id)
        .options(selectinload(AnomalyEvent.camera), selectinload(AnomalyEvent.zone))
    )
    result = EventRead.model_validate(loaded)
    if created:
        alarm_broadcaster.publish("event.created", result)
    return result


@router.get(
    "/cameras",
    response_model=list[InternalCameraRead],
    summary="Dedektör için aktif kameralar",
)
def list_internal_cameras(db: DbSession):
    """Yalnızca aktif kameralar, id sırasıyla. `stream_url` parolası **açık** döner:
    bu uç yalnızca dedektör içindir, anahtarla korunur ve panelde kullanılmaz.

    Her kamerada `checks` (`helmet`, `vest`; en az biri, sıra sabit) açık KKD kontrollerini söyler;
    dedektör baret/yelek kontrolünü buna göre açar.

    Her kamerada `zones` bulunur: kameranın yalnızca aktif bölgeleri, id sırasıyla
    (`id`, `name`, `polygon` 0–1 normalize `[x, y]`, `rule_type`); bölgesi yoksa boş liste.
    `rule_type`'a göre süzme yapılmaz, dedektör yasaklı bölge dışındakileri kendisi yok sayar.
    Toplam 2 sorgu çalışır. Dedektör listeyi 30 sn'de bir çeker; silinen bölgeye bu sürede
    gelen olay yine kabul edilir.
    """
    cameras = db.scalars(select(Camera).where(Camera.is_active).order_by(Camera.id)).all()
    zones_by_camera: dict[int, list[InternalZoneRead]] = {camera.id: [] for camera in cameras}
    if cameras:
        zones = db.scalars(
            select(Zone)
            .where(Zone.is_active, Zone.camera_id.in_(zones_by_camera))
            .order_by(Zone.id)
        ).all()
        for zone in zones:
            zones_by_camera[zone.camera_id].append(InternalZoneRead.model_validate(zone))
    return [
        InternalCameraRead(
            id=camera.id,
            stream_url=camera.stream_url,
            is_active=camera.is_active,
            checks=camera.checks,
            zones=zones_by_camera[camera.id],
        )
        for camera in cameras
    ]
