from typing import Annotated
from urllib.parse import urlsplit, urlunsplit

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, computed_field, field_validator

from app.models.enums import CameraCheck, ZoneRuleType
from app.schemas.common import UtcDateTime

CameraName = Annotated[str, Field(min_length=1, max_length=100)]
CameraArea = Annotated[str, Field(min_length=1, max_length=50, description="Kamera grubu (Üretim, Depo...)")]
CameraLocation = Annotated[str, Field(max_length=255, description="Kameranın tam yeri")]
StreamUrl = Annotated[str, Field(min_length=1, max_length=500, description="RTSP adresi ya da video dosyası yolu")]


def normalize_checks(checks: list[CameraCheck]) -> list[CameraCheck]:
    """Tekrarları atar ve sırayı sabitler (`helmet`, `vest`)."""
    return [check for check in CameraCheck if check in checks]


CheckList = Annotated[
    list[CameraCheck],
    Field(
        min_length=1,
        description="Açık KKD kontrolleri: `helmet`, `vest`. En az biri; tekrarlar atılır, sıra sabittir",
    ),
    AfterValidator(normalize_checks),
]

MASK = "***"
"""Yanıtta parolanın yerine yazılan işaret."""


def mask_stream_url(url: str | None) -> str | None:
    """Adresteki parolayı `***` ile değiştirir: `rtsp://user:pass@host` → `rtsp://user:***@host`."""
    if not url:
        return url
    parts = urlsplit(url)
    if parts.password is None:
        return url
    userinfo, _, hostinfo = parts.netloc.rpartition("@")
    username = userinfo.split(":", 1)[0]
    return urlunsplit(parts._replace(netloc=f"{username}:{MASK}@{hostinfo}"))


def camera_code(camera_id: int) -> str:
    """Kameranın okunabilir kodu: 3 → `KAM-03`."""
    return f"KAM-{camera_id:02d}"


class CameraCreate(BaseModel):
    """`POST /api/cameras` gövdesi."""

    name: CameraName
    area: CameraArea
    stream_url: StreamUrl
    location: CameraLocation | None = None
    is_active: bool = True
    checks: CheckList = Field(default_factory=lambda: [CameraCheck.helmet])


class CameraUpdate(BaseModel):
    """`PATCH /api/cameras/{id}` gövdesi. Gönderilmeyen alan değişmez.

    `name`, `area`, `is_active` ve `checks` için `null` kabul edilmez; `checks` boş olamaz. `stream_url` maskeli hâliyle
    geri gelirse eski adres korunur.
    """

    name: CameraName = Field(default=None)
    area: CameraArea = Field(default=None)
    stream_url: StreamUrl | None = None
    location: CameraLocation | None = None
    is_active: bool = Field(default=None)
    checks: CheckList = Field(default=None)


class CameraRead(BaseModel):
    """Kamera yanıtı. `code` id'den üretilir, `stream_url` içindeki parola maskelenir."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    area: str
    location: str | None
    stream_url: str | None
    is_active: bool
    checks: list[CameraCheck]
    created_at: UtcDateTime

    @field_validator("stream_url")
    @classmethod
    def _mask(cls, value: str | None) -> str | None:
        return mask_stream_url(value)

    @computed_field
    @property
    def code(self) -> str:
        return camera_code(self.id)


class CameraListItem(CameraRead):
    """`GET /api/cameras` öğesi: `CameraRead` + dedektöre göre çevrimiçi durumu."""

    online: bool | None = Field(
        default=None,
        description=(
            "Dedektör `/health`'e göre: çevrimiçiyse `true`, değilse ya da kamera pasifse `false`; "
            "dedektör adresi yoksa ya da ulaşılamıyorsa `null`. Birkaç saniye önbelleklenir."
        ),
    )


class InternalZoneRead(BaseModel):
    """`GET /api/internal/cameras` içindeki aktif bölge. Dedektörün yasaklı bölge kontrolü içindir."""

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "id": 7,
                "name": "Pres Alanı",
                "polygon": [[0.1, 0.2], [0.6, 0.2], [0.6, 0.9], [0.1, 0.9]],
                "rule_type": "restricted",
            }
        },
    )

    id: int
    name: str
    polygon: list[list[float]] = Field(description="[[x, y], ...], 0–1 normalize, veritabanındaki gibi")
    rule_type: ZoneRuleType


class InternalCameraRead(BaseModel):
    """`GET /api/internal/cameras` öğesi. Dedektör bağlanabilsin diye `stream_url` maskelenmez."""

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "id": 1,
                "stream_url": "rtsp://admin:gizli123@10.0.1.11/stream",
                "is_active": True,
                "checks": ["helmet", "vest"],
                "zones": [
                    {
                        "id": 7,
                        "name": "Pres Alanı",
                        "polygon": [[0.1, 0.2], [0.6, 0.2], [0.6, 0.9], [0.1, 0.9]],
                        "rule_type": "restricted",
                    },
                    {
                        "id": 9,
                        "name": "Rampa",
                        "polygon": [[0, 0], [1, 0], [1, 1]],
                        "rule_type": "ppe_helmet",
                    },
                ],
            }
        },
    )

    id: int
    stream_url: str | None
    is_active: bool
    checks: list[CameraCheck] = Field(
        description="Açık KKD kontrolleri: `helmet` (baret), `vest` (yelek); en az biri, sıra sabit"
    )
    zones: list[InternalZoneRead] = Field(
        default_factory=list,
        description="Kameranın aktif bölgeleri, id sırasıyla; bölgesi yoksa boş liste",
    )
