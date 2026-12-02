"""Backend'e gönderilen olay biçimi (POST /api/internal/events)."""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


@dataclass
class ViolationEvent:
    camera_id: int
    type: str
    confidence: float
    bbox: list[float]           # [x1, y1, x2, y2], kareye göre 0-1
    track_id: int | None
    model_version: str
    timestamp: str = field(default_factory=utc_now_iso)
    zone_id: int | None = None
    # Tekrar gönderimde backend'in aynı olayı ikinci kez kaydetmemesi için.
    event_id: str = field(default_factory=lambda: str(uuid.uuid4()))

    def to_dict(self) -> dict:
        d = asdict(self)
        d["bbox"] = [round(float(v), 4) for v in d["bbox"]]
        return d
