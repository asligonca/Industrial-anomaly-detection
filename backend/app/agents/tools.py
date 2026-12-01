"""Ajan araçları: LLM'in function calling ile çağırdığı, yalnızca okuyan fonksiyonlar.

Her araç bir Pydantic girdi şeması, `db` alan sade bir fonksiyon ve kısa Türkçe açıklamadan
oluşur; hepsi `TOOLS` kayıt defterinde durur. Gemini function declaration'ları şemalardan
(`input_model.model_json_schema(by_alias=True)`) üretilecek.

Çıktılar JSON'a çevrilebilir, LLM'e gidecek kadar kısa dict'lerdir. Beklenen hatalar (olay yok,
geçersiz argüman) exception değil `{"error": "..."}` olarak döner; model bunu okuyup kullanıcıya
açıklayabilir. Hiçbir araç veritabanına yazmaz: `acknowledge_alarm` yalnızca öneri üretir,
uygulama ön yüzde kullanıcı onayıyla `PATCH /api/events/{id}/status` üzerinden yapılır.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session, selectinload

from app.models import AlarmAction, AnomalyEvent, Camera
from app.models.enums import EventStatus, EventType
from app.schemas.camera import camera_code
from app.schemas.common import as_utc, to_iso_z
from app.schemas.event import event_code
from app.services.events import FACILITY_TZ, EventFilters, apply_filters

DEFAULT_LIMIT = 20
MAX_LIMIT = 50
OPEN_STATUSES = (EventStatus.new, EventStatus.reviewing)


def _utc_iso(value: datetime | None) -> str | None:
    """Tarihi UTC ve `Z` ile biten ISO 8601 metne çevirir."""
    return to_iso_z(as_utc(value)) if value is not None else None


def _local_iso(value: datetime | None) -> str | None:
    """Tarihi tesis saatiyle (İstanbul) ISO 8601 metne çevirir."""
    return as_utc(value).astimezone(FACILITY_TZ).isoformat() if value is not None else None


def _not_found(event_id: int) -> dict[str, Any]:
    return {"error": f"{event_code(event_id)} bulunamadı"}


class _ToolInput(BaseModel):
    """Araç girdilerinin ortak ayarı: bilinmeyen alan hata verir."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class GetEventsInput(_ToolInput):
    since_minutes: int | None = Field(
        None, ge=1, description="Son kaç dakikanın olayları; `from` ile birlikte verilmez"
    )
    from_: AwareDatetime | None = Field(
        None, alias="from", description="Başlangıç, saat dilimli ISO tarih-saat"
    )
    to: AwareDatetime | None = Field(None, description="Bitiş, saat dilimli ISO tarih-saat, dahil")
    area: str | None = Field(None, description="Kamera alanı, ör. `Üretim`")
    camera_id: int | None = Field(None, description="Kamera id'si")
    type: list[EventType] = Field([], description="Olay türleri; boşsa hepsi")
    status: list[EventStatus] = Field(
        [], description="Olay durumları; açık olaylar için `new` ve `reviewing`"
    )
    limit: int = Field(
        DEFAULT_LIMIT, ge=1, description=f"Dönecek en fazla olay, üst sınır {MAX_LIMIT}"
    )

    @field_validator("limit")
    @classmethod
    def _clamp_limit(cls, value: int) -> int:
        """Üst sınırı aşan limit hata yerine sınıra indirilir; `total` gerçek sayıyı gösterir."""
        return min(value, MAX_LIMIT)


class EventIdInput(_ToolInput):
    event_id: int = Field(description="Olayın sayısal id'si (`OLY-014` için 14)")


class GetCameraStatusInput(_ToolInput):
    pass


def get_events(db: Session, params: GetEventsInput) -> dict[str, Any]:
    """Filtrelenmiş olaylar, en yeni önce. `total` ve `by_type` limitten bağımsız, filtrenin tamamı."""
    if params.since_minutes is not None and params.from_ is not None:
        return {"error": "`since_minutes` ve `from` birlikte verilemez"}
    from_utc = params.from_.astimezone(UTC) if params.from_ else None
    if params.since_minutes is not None:
        from_utc = datetime.now(UTC) - timedelta(minutes=params.since_minutes)
    to_utc = params.to.astimezone(UTC) if params.to else None
    if from_utc and to_utc and from_utc > to_utc:
        return {"error": "`from`, `to`'dan sonra olamaz"}
    filters = EventFilters(
        camera_id=[params.camera_id] if params.camera_id is not None else [],
        area=params.area,
        type=[t.value for t in params.type],
        status=params.status,
        from_=from_utc,
        to=to_utc,
    )
    count_stmt = apply_filters(
        select(AnomalyEvent.type, func.count()), filters, db
    ).group_by(AnomalyEvent.type)
    by_type = {
        event_type.value: count
        for event_type, count in sorted(db.execute(count_stmt), key=lambda row: (-row[1], row[0]))
    }
    item_stmt = (
        apply_filters(
            select(AnomalyEvent).options(selectinload(AnomalyEvent.camera)), filters, db
        )
        .order_by(AnomalyEvent.created_at.desc(), AnomalyEvent.id.desc())
        .limit(params.limit)
    )
    items = [
        {
            "id": event.id,
            "code": event_code(event.id),
            "camera": event.camera.name,
            "area": event.camera.area,
            "type": event.type.value,
            "severity": event.severity.value,
            "status": event.status.value,
            "created_at": _utc_iso(event.created_at),
            "created_at_local": _local_iso(event.created_at),
        }
        for event in db.scalars(item_stmt)
    ]
    return {"total": sum(by_type.values()), "by_type": by_type, "items": items}


def get_event_summary(db: Session, params: EventIdInput) -> dict[str, Any]:
    """Olayın detayı ve durum geçmişi (eskiden yeniye). Görüntü yolu dönmez, yalnızca var mı."""
    event = db.scalar(
        select(AnomalyEvent)
        .where(AnomalyEvent.id == params.event_id)
        .options(
            selectinload(AnomalyEvent.camera),
            selectinload(AnomalyEvent.zone),
            selectinload(AnomalyEvent.actions).selectinload(AlarmAction.user),
        )
    )
    if event is None:
        return _not_found(params.event_id)
    return {
        "id": event.id,
        "code": event_code(event.id),
        "camera": event.camera.name,
        "area": event.camera.area,
        "location": event.camera.location,
        "zone": event.zone.name if event.zone else None,
        "type": event.type.value,
        "severity": event.severity.value,
        "confidence": round(event.confidence, 2),
        "status": event.status.value,
        "model_version": event.model_version,
        "has_snapshot": bool(event.snapshot_path),
        "created_at": _utc_iso(event.created_at),
        "created_at_local": _local_iso(event.created_at),
        "history": [
            {
                "from_status": action.from_status.value,
                "to_status": action.to_status.value,
                "note": action.note,
                "user": action.user.username if action.user else None,
                "created_at": _utc_iso(action.created_at),
                "created_at_local": _local_iso(action.created_at),
            }
            for action in event.actions
        ],
    }


def get_camera_status(db: Session, params: GetCameraStatusInput) -> dict[str, Any]:
    """Bütün kameralar (pasifler dahil), açık olay sayısı ve son olay zamanı.

    Açık olay = `new` ya da `reviewing`. Sayımlar tek `GROUP BY` sorgusuyla yapılır.
    Akış adresi (`stream_url`) dönmez.
    """
    stats = {
        camera_id: (open_count, last_at)
        for camera_id, open_count, last_at in db.execute(
            select(
                AnomalyEvent.camera_id,
                func.count(case((AnomalyEvent.status.in_(OPEN_STATUSES), 1))),
                func.max(AnomalyEvent.created_at),
            ).group_by(AnomalyEvent.camera_id)
        )
    }
    cameras = db.scalars(select(Camera).order_by(Camera.id)).all()
    items = []
    for camera in cameras:
        open_count, last_at = stats.get(camera.id, (0, None))
        items.append(
            {
                "id": camera.id,
                "code": camera_code(camera.id),
                "name": camera.name,
                "area": camera.area,
                "location": camera.location,
                "is_active": camera.is_active,
                "open_events": open_count,
                "last_event_at": _utc_iso(last_at),
                "last_event_at_local": _local_iso(last_at),
            }
        )
    return {
        "total": len(items),
        "active": sum(1 for item in items if item["is_active"]),
        "items": items,
    }


def acknowledge_alarm(db: Session, params: EventIdInput) -> dict[str, Any]:
    """Olayı incelemeye almayı önerir; durumu DEĞİŞTİRMEZ, veritabanına yazmaz.

    Yalnızca `new` olaylar için `{"action": {"type": "acknowledge_alarm", "event_id": n}}` döner
    (ön yüzdeki `AssistantAction`); kullanıcı onaylarsa ön yüz olayı `reviewing` yapar.
    Durum kuralları `confirmed` / `false_alarm` → `reviewing` geçişine izin verse de asistan
    bunu önermez: kapanmış bir olayı yeniden açmak bilinçli bir kullanıcı kararı olmalı, sohbette
    tek tıkla onaylanan bir öneri olmamalı. Bu durumlarda ve olay zaten incelenirken neden
    önerilmediğini anlatan `{"error": "..."}` döner.
    """
    event = db.get(AnomalyEvent, params.event_id)
    if event is None:
        return _not_found(params.event_id)
    code = event_code(event.id)
    if event.status == EventStatus.reviewing:
        return {"error": f"{code} zaten inceleniyor"}
    if event.status != EventStatus.new:
        return {
            "error": (
                f"{code} kapanmış ({event.status.value}), yeniden açmak için olay detayını kullanın"
            )
        }
    return {"action": {"type": "acknowledge_alarm", "event_id": event.id}}


@dataclass(frozen=True)
class Tool:
    """Kayıt defterindeki bir araç."""

    name: str
    description: str
    input_model: type[BaseModel]
    func: Callable[[Session, Any], dict[str, Any]]


TOOLS: dict[str, Tool] = {
    tool.name: tool
    for tool in (
        Tool(
            "get_events",
            "Olayları (ihlalleri) zamana, alana, kameraya, türe ve duruma göre listeler; "
            "toplam sayı ve türe göre dağılım verir. Saatler UTC ve İstanbul saatiyle döner.",
            GetEventsInput,
            get_events,
        ),
        Tool(
            "get_event_summary",
            "Tek bir olayın detayını ve durum geçmişini (kim, ne zaman, hangi duruma) verir.",
            EventIdInput,
            get_event_summary,
        ),
        Tool(
            "get_camera_status",
            "Kameraları, aktif olup olmadıklarını, açık olay sayılarını ve son olay zamanını verir.",
            GetCameraStatusInput,
            get_camera_status,
        ),
        Tool(
            "acknowledge_alarm",
            "Yeni bir olayı incelemeye almayı kullanıcıya önerir. Durumu kendisi değiştirmez; "
            "kullanıcı onaylarsa olay incelemeye alınır. Yalnızca durumu `new` olan olaylar için.",
            EventIdInput,
            acknowledge_alarm,
        ),
    )
}


def _validation_message(exc: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(part) for part in error['loc']) or 'girdi'}: {error['msg']}"
        for error in exc.errors()
    )


def run_tool(db: Session, name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
    """Aracı adıyla çalıştırır. Bilinmeyen araç ya da geçersiz argüman `{"error": ...}` döner."""
    tool = TOOLS.get(name)
    if tool is None:
        return {"error": f"Bilinmeyen araç: {name}"}
    try:
        params = tool.input_model.model_validate(args or {})
    except ValidationError as exc:
        return {"error": f"Geçersiz argüman: {_validation_message(exc)}"}
    return tool.func(db, params)
