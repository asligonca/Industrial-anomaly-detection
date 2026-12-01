"""Dedektörden gelen olayı kaydetme: tekrar kontrolü, bastırma, görüntü ve audit."""

import logging
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, BinaryIO

from fastapi import HTTPException, UploadFile, status
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import AnomalyEvent, Camera, Zone
from app.models.enums import EVENT_TYPE_SEVERITY, AuditAction, AuditTargetType
from app.schemas.event import InternalEventCreate, event_code
from app.services.audit import record_audit

log = logging.getLogger(__name__)

SNAPSHOT_SUBDIR = "snapshots"
MAX_SNAPSHOT_BYTES = 5 * 1024 * 1024
JPEG_CONTENT_TYPE = "image/jpeg"
JPEG_MAGIC = b"\xff\xd8\xff"
MAX_FUTURE_SKEW = timedelta(seconds=60)


def _data_error(loc: tuple[Any, ...], message: str, error_type: str, value: Any) -> dict[str, Any]:
    return {"type": error_type, "loc": ["body", "data", *loc], "msg": message, "input": value}


def _unprocessable(errors: list[dict[str, Any]]) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, errors)


def parse_event_data(raw: str) -> InternalEventCreate:
    """`data` form alanını doğrular. Hatalar FastAPI biçiminde, `loc` `["body", "data", ...]`."""
    try:
        return InternalEventCreate.model_validate_json(raw)
    except ValidationError as exc:
        errors = [
            _data_error(err["loc"], err["msg"], err["type"], err.get("input"))
            for err in exc.errors(include_url=False, include_context=False)
        ]
        raise _unprocessable(errors)


def read_snapshot(upload: UploadFile | None) -> bytes | None:
    """Yüklenen görüntüyü doğrular ve içeriğini döner; görüntü yoksa `None`.

    En fazla `MAX_SNAPSHOT_BYTES + 1` bayt okunur: dosyanın tamamı belleğe alınmadan sınır
    aşımı anlaşılır (413). İçerik başlığı `image/jpeg` değilse ya da dosya JPEG imzasıyla
    başlamıyorsa 422.
    """
    if upload is None:
        return None
    if upload.content_type != JPEG_CONTENT_TYPE:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            [
                {
                    "type": "snapshot_type",
                    "loc": ["body", "snapshot"],
                    "msg": "Görüntü yalnızca JPEG (image/jpeg) olabilir",
                    "input": upload.content_type,
                }
            ],
        )
    content = _read_limited(upload.file, MAX_SNAPSHOT_BYTES)
    if not content.startswith(JPEG_MAGIC):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            [
                {
                    "type": "snapshot_type",
                    "loc": ["body", "snapshot"],
                    "msg": "Dosya içeriği JPEG değil",
                    "input": None,
                }
            ],
        )
    return content


def _read_limited(stream: BinaryIO, limit: int) -> bytes:
    """Akıştan en fazla `limit + 1` bayt okur; `limit`'i aşarsa 413."""
    content = stream.read(limit + 1)
    if len(content) > limit:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            f"Görüntü en fazla {limit // (1024 * 1024)} MB olabilir",
        )
    return content


def save_snapshot(content: bytes) -> str | None:
    """Görüntüyü `MEDIA_DIR/snapshots/<rastgele>.jpg` olarak yazar ve göreli yolu döner.

    Yazma başarısız olursa uyarı loglanır ve `None` döner: olay görüntüsüz kaydedilir.
    """
    relative = f"{SNAPSHOT_SUBDIR}/{uuid.uuid4().hex}.jpg"
    target = Path(settings.media_dir) / relative
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as file:
            file.write(content)
    except OSError:
        log.warning("Olay görüntüsü yazılamadı, olay görüntüsüz kaydediliyor", exc_info=True)
        return None
    return relative


def delete_snapshot(relative: str | None) -> None:
    """Kaydedilmeyen olay için yazılmış görüntüyü siler; hata olursa yalnızca loglar."""
    if relative is None:
        return
    try:
        (Path(settings.media_dir) / relative).unlink(missing_ok=True)
    except OSError:
        log.warning("Kullanılmayan görüntü silinemedi: %s", relative, exc_info=True)


def resolve_created_at(timestamp: datetime, now: datetime | None = None) -> datetime:
    """Olay zamanını UTC'ye çevirir; sunucu saatinden 60 sn'den fazla ilerideyse sunucu saati."""
    now = now or datetime.now(UTC)
    value = timestamp.astimezone(UTC)
    return now if value > now + MAX_FUTURE_SKEW else value


def find_by_event_id(db: Session, event_id: str) -> AnomalyEvent | None:
    return db.scalar(select(AnomalyEvent).where(AnomalyEvent.event_id == event_id))


def find_duplicate(
    db: Session, payload: InternalEventCreate, created_at: datetime
) -> AnomalyEvent | None:
    """Aynı kamera + track + türde, pencere içinde (iki yönde) açılmış en yeni olay.

    `track_id` yoksa ya da pencere 0 ise bastırma yapılmaz. Pencere dedektörün zamanına
    göre ölçülür: geç ulaşan tekrar gönderimler de doğru eşleşir.
    """
    window = settings.duplicate_window_seconds
    if payload.track_id is None or window <= 0:
        return None
    delta = timedelta(seconds=window)
    return db.scalar(
        select(AnomalyEvent)
        .where(
            AnomalyEvent.camera_id == payload.camera_id,
            AnomalyEvent.track_id == payload.track_id,
            AnomalyEvent.type == payload.type,
            AnomalyEvent.created_at >= created_at - delta,
            AnomalyEvent.created_at <= created_at + delta,
        )
        .order_by(AnomalyEvent.created_at.desc(), AnomalyEvent.id.desc())
        .limit(1)
    )


def validate_references(db: Session, payload: InternalEventCreate) -> None:
    """Kamera var ve aktif olmalı; bölge verilmişse var olmalı ve aynı kameraya ait olmalı."""
    camera = db.get(Camera, payload.camera_id)
    if camera is None or not camera.is_active:
        raise _unprocessable(
            [
                _data_error(
                    ("camera_id",),
                    "Kamera bulunamadı ya da pasif",
                    "invalid_camera",
                    payload.camera_id,
                )
            ]
        )
    if payload.zone_id is None:
        return
    zone = db.get(Zone, payload.zone_id)
    if zone is None or zone.camera_id != payload.camera_id:
        raise _unprocessable(
            [
                _data_error(
                    ("zone_id",),
                    "Bölge bulunamadı ya da bu kameraya ait değil",
                    "invalid_zone",
                    payload.zone_id,
                )
            ]
        )


def ingest_event(
    db: Session, payload: InternalEventCreate, snapshot: UploadFile | None
) -> tuple[AnomalyEvent, bool]:
    """Olayı kaydeder; `(olay, yeni_mi)` döner.

    Sıra: aynı `event_id` → mevcut olay; kamera/bölge kontrolü (422); bastırma → mevcut olay;
    görüntü doğrulama (413/422) ve yazma; kayıt + `event.created` audit tek commit'te.
    Aynı `event_id` eş zamanlı gelirse unique index çakışması yakalanır, mevcut olay döner.
    """
    event_id = str(payload.event_id)
    existing = find_by_event_id(db, event_id)
    if existing is not None:
        return existing, False

    validate_references(db, payload)
    created_at = resolve_created_at(payload.timestamp)
    duplicate = find_duplicate(db, payload, created_at)
    if duplicate is not None:
        return duplicate, False

    content = read_snapshot(snapshot)
    snapshot_path = save_snapshot(content) if content is not None else None

    event = AnomalyEvent(
        camera_id=payload.camera_id,
        zone_id=payload.zone_id,
        type=payload.type,
        severity=EVENT_TYPE_SEVERITY[payload.type],
        confidence=payload.confidence,
        bbox=payload.bbox,
        snapshot_path=snapshot_path,
        track_id=payload.track_id,
        model_version=payload.model_version,
        event_id=event_id,
        created_at=created_at,
    )
    db.add(event)
    try:
        db.flush()
        record_audit(
            db,
            None,
            AuditAction.event_created,
            AuditTargetType.event,
            event.id,
            label=event_code(event.id),
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        delete_snapshot(snapshot_path)
        existing = find_by_event_id(db, event_id)
        if existing is None:
            raise
        return existing, False
    log.info(
        "Olay kaydedildi: %s kamera=%s tür=%s", event_code(event.id), event.camera_id, event.type
    )
    return event, True
