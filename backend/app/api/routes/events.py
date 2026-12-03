from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import CurrentUser, DbSession, PaginationParams, paginate, user_from_token
from app.api.errors import ASSISTANT_RESPONSES, UNAUTHORIZED_RESPONSE
from app.core.config import settings
from app.models import AlarmAction, AnomalyEvent
from app.models.enums import EVENT_STATUS_TRANSITIONS, AuditAction, AuditTargetType
from app.schemas.agent import EventAnalysisRead
from app.schemas.common import Page
from app.schemas.event import (
    EventDetail,
    EventRead,
    EventStats,
    EventStatusUpdate,
    event_code,
)
from app.services.alarms import alarm_broadcaster
from app.services.assistant import get_or_create_analysis
from app.services.audit import record_audit
from app.services.events import (
    EventFilters,
    EventSort,
    apply_filters,
    apply_sort,
    build_stats,
    get_event_filters,
)

router = APIRouter(prefix="/events", tags=["events"], responses=UNAUTHORIZED_RESPONSE)

Filters = Annotated[EventFilters, Depends(get_event_filters)]


@router.get("/stats", response_model=EventStats, summary="Olay istatistikleri")
def event_stats(db: DbSession, filters: Filters, _user: CurrentUser):
    """Türe, kameraya, güne ve saate göre olay sayıları. Liste ile aynı filtreleri alır.

    Gün ve saat İstanbul saatine göre; `by_hour` her zaman 24 kayıt (olay olmayan saat 0).
    """
    return build_stats(db, filters)


@router.get("", response_model=Page[EventRead], summary="Olayları listele")
def list_events(
    db: DbSession,
    pagination: PaginationParams,
    filters: Filters,
    _user: CurrentUser,
    sort: Annotated[
        EventSort,
        Query(description="Alan adı, başında `-` azalan. `severity`: critical > high > medium > info"),
    ] = "-created_at",
):
    """Filtrelenmiş ve sıralanmış olaylar. `total` filtrelenmiş toplam; kamera ve bölge özeti dahil."""
    stmt = select(AnomalyEvent).options(
        selectinload(AnomalyEvent.camera), selectinload(AnomalyEvent.zone)
    )
    stmt = apply_sort(apply_filters(stmt, filters, db), sort)
    return paginate(db, stmt, pagination, EventRead)


def _load_event_detail(db: Session, event_id: int) -> AnomalyEvent:
    """Olayı kamera, bölge ve durum geçmişiyle birlikte yükler; yoksa 404."""
    event = db.scalar(
        select(AnomalyEvent)
        .where(AnomalyEvent.id == event_id)
        .options(
            selectinload(AnomalyEvent.camera),
            selectinload(AnomalyEvent.zone),
            selectinload(AnomalyEvent.actions).selectinload(AlarmAction.user),
        )
    )
    if event is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Olay bulunamadı")
    return event


@router.get(
    "/{event_id}",
    response_model=EventDetail,
    summary="Olay detayı",
    responses={404: {"description": "Olay bulunamadı"}},
)
def get_event(event_id: int, db: DbSession, _user: CurrentUser):
    """Liste öğesi + durum geçmişi (`actions`, eskiden yeniye)."""
    return EventDetail.model_validate(_load_event_detail(db, event_id))


@router.get(
    "/{event_id}/analysis",
    response_model=EventAnalysisRead,
    summary="Olayın ajan analizi",
    responses={404: {"description": "Olay bulunamadı"}, **ASSISTANT_RESPONSES},
)
def get_event_analysis(event_id: int, db: DbSession, _user: CurrentUser):
    """Ajanların sırayla verdiği kararlar: `{event_id, steps: [{agent, at, text}], total_ms}`.

    İlk istekte analiz üretilip kaydedilir, sonrakiler kaydı döner. Üretilemezse 503, süre
    aşılırsa 504; ikisinde de kayıt açılmaz, sonraki istek yeniden dener.
    """
    return get_or_create_analysis(db, event_id)


def _snapshot_file(snapshot_path: str | None) -> Path | None:
    """DB'deki göreli yolu `MEDIA_DIR` içinde gerçek bir dosyaya çevirir.

    Yol boşsa, `MEDIA_DIR` dışına çıkıyorsa (`..`, mutlak yol, bağlantı) ya da dosya yoksa `None`.
    """
    if not snapshot_path:
        return None
    root = Path(settings.media_dir).resolve()
    candidate = (root / snapshot_path).resolve()
    if not candidate.is_relative_to(root) or not candidate.is_file():
        return None
    return candidate


@router.get(
    "/{event_id}/snapshot",
    response_class=FileResponse,
    summary="Olay görüntüsü",
    responses={
        200: {"content": {"image/jpeg": {}}, "description": "JPEG görüntü"},
        404: {"description": "Olay ya da görüntüsü yok"},
    },
)
def get_event_snapshot(
    event_id: int,
    db: DbSession,
    token: Annotated[
        str | None,
        Query(description="JWT; `<img>` başlık gönderemediği için sorgu parametresiyle"),
    ] = None,
):
    """Olayın JPEG karesini döner; `snapshot_url` bu adresi gösterir.

    Token `?token=` ile gelir (geçersiz, süresi dolmuş ya da yoksa 401). Erişim loglarında
    `token` değeri maskelenir. Olay ya da görüntü yoksa 404.
    """
    user_from_token(db, token)
    event = db.get(AnomalyEvent, event_id)
    if event is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Olay bulunamadı")
    path = _snapshot_file(event.snapshot_path)
    if path is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Olayın görüntüsü yok")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private"})


@router.patch(
    "/{event_id}/status",
    response_model=EventDetail,
    summary="Olay durumunu değiştir",
    responses={
        404: {"description": "Olay bulunamadı"},
        409: {"description": "Bu durum geçişine izin verilmiyor (aynı duruma geçiş dahil)"},
    },
)
def change_event_status(
    event_id: int, payload: EventStatusUpdate, db: DbSession, user: CurrentUser
):
    """Olayın durumunu değiştirir (admin ve operatör); yanıt güncel olay detayıdır.

    İzinli geçişler: new → reviewing | confirmed | false_alarm; reviewing → new | confirmed |
    false_alarm; confirmed / false_alarm → reviewing. Diğerleri 409. Not kırpılır, boşsa `null`.
    Durum, `alarm_actions` kaydı ve `event.status_changed` denetim kaydı tek commit'te yazılır.
    Commit'ten sonra `WS /ws/alarms`'a `event.updated` (liste öğesi biçiminde) gider.
    """
    event = _load_event_detail(db, event_id)
    from_status = event.status
    to_status = payload.status
    if to_status not in EVENT_STATUS_TRANSITIONS[from_status]:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Olay durumu {from_status.value} → {to_status.value} olarak değiştirilemez",
        )
    event.status = to_status
    db.add(
        AlarmAction(
            event_id=event.id,
            user_id=user.id,
            from_status=from_status,
            to_status=to_status,
            note=payload.note,
        )
    )
    record_audit(
        db,
        user,
        AuditAction.event_status_changed,
        AuditTargetType.event,
        event.id,
        label=event_code(event.id),
        details={"from": from_status.value, "to": to_status.value},
    )
    db.commit()
    updated = _load_event_detail(db, event_id)
    alarm_broadcaster.publish("event.updated", EventRead.model_validate(updated))
    return EventDetail.model_validate(updated)
