from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import JSON, DateTime, ForeignKey, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.anomaly_event import AnomalyEvent


class EventAnalysis(Base):
    """Bir olayın ajan analizi; olay başına en fazla bir kayıt (`event_id` unique).

    `created_at` Python tarafında da doldurulur: SQLite'ın `CURRENT_TIMESTAMP`'i saniye
    hassasiyetindedir ve gün sınırı karşılaştırmasıyla aynı biçimde yazılmaz.
    """

    __tablename__ = "event_analyses"

    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("anomaly_events.id"), unique=True)
    steps: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    total_ms: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), server_default=func.now()
    )

    event: Mapped["AnomalyEvent"] = relationship()
