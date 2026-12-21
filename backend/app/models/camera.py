from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import JSON, DateTime, String, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import CameraCheck

if TYPE_CHECKING:
    from app.models.zone import Zone


def default_checks() -> list[str]:
    """Yeni kameranın varsayılan kontrolleri: yalnızca baret."""
    return [CameraCheck.helmet.value]


class Camera(Base):
    __tablename__ = "cameras"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    area: Mapped[str] = mapped_column(String(50))
    location: Mapped[str | None] = mapped_column(String(255))
    stream_url: Mapped[str | None] = mapped_column(String(500))
    is_active: Mapped[bool] = mapped_column(default=True)
    checks: Mapped[list[str]] = mapped_column(
        JSON, default=default_checks, server_default=text("""'["helmet"]'""")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    zones: Mapped[list["Zone"]] = relationship(back_populates="camera")
