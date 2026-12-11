from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Akıllı Güvenlik API"
    database_url: str = "sqlite:///./app.db"
    jwt_secret_key: str = Field(
        min_length=32, description="JWT imza anahtarı; zorunlu, varsayılanı yok"
    )
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = Field(default=60, ge=1)
    cors_origins: list[str] = ["http://localhost:5173"]
    internal_api_key: str = Field(
        default="", description="Dedektörün `X-API-Key` başlığı; boşsa internal uçlar 503 döner"
    )
    media_dir: Path = Field(
        default=Path("media"), description="Olay görüntülerinin kök klasörü"
    )
    snapshot_retention_days: int = Field(
        default=30,
        ge=0,
        description="Olay görüntülerinin saklandığı gün sayısı; 0 = temizlik kapalı",
    )
    duplicate_window_seconds: int = Field(
        default=30,
        ge=0,
        description="Aynı kamera + track + türde tekrar olay açılmayan süre; 0 = bastırma kapalı",
    )
    detector_stream_url: str = Field(
        default="",
        description="Dedektörün akış sunucusu (ör. `http://127.0.0.1:8001`); boşsa canlı akış 503",
    )
    detector_stream_key: str = Field(
        default="", description="Dedektör akış sunucusunun `X-API-Key` değeri (`stream.api_key`)"
    )
    gemini_api_key: str = Field(
        default="",
        description="Gemini API anahtarı; boşsa asistan ve analiz kapalı, ajanlar `down` görünür",
    )
    gemini_model: str = Field(
        default="gemini-3.8-flash",
        description="Asistan ve analizin kullandığı Gemini modeli; varsayılanı Emre değiştirebilir",
    )
    assistant_timeout_seconds: float = Field(
        default=20, gt=0, description="Asistan ya da analiz bu sürede bitmezse 504"
    )
    assistant_rate_limit_per_minute: int = Field(
        default=10, ge=1, description="Kullanıcı başına dakikadaki asistan sorusu; aşılırsa 429"
    )

    model_config = SettingsConfigDict(env_file=".env")


settings = Settings()
