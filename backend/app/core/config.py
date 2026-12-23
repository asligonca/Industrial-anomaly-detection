from pathlib import Path
from typing import Literal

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
        description="Gemini API anahtarı; bu, Groq ve OpenAI anahtarlarının üçü de boşsa asistan ve analiz "
        "kapalı, Mevzuat ve Koordinatör `down`",
    )
    gemini_model: str = Field(
        default="gemini-3.5-flash",
        description="Asistan ve analizin kullandığı Gemini modeli; 3.8-flash araçlı yanıtta 20 sn sınırını aşıyor",
    )
    gemini_fallback_models: str = Field(
        default="",
        description="Ana model yoğun/yanıtsızken sırayla denenecek yedek Gemini modelleri (virgülle)",
    )
    gemini_thinking_level: Literal["", "minimal", "low", "medium", "high"] = Field(
        default="low",
        description="Gemini düşünme seviyesi; düşük seviye gecikmeyi azaltır, boş = modelin varsayılanı",
    )
    groq_api_key: str = Field(
        default="",
        description="Groq anahtarı; doluysa Gemini'den sonra yedek sağlayıcı olarak denenir",
    )
    groq_model: str = Field(
        default="openai/gpt-oss-120b", description="Yedek sağlayıcının modeli (Groq)"
    )
    openai_api_key: str = Field(
        default="",
        description="OpenAI ya da OpenAI uyumlu sağlayıcının anahtarı; boşsa bu sağlayıcı atlanır",
    )
    openai_base_url: str = Field(
        default="https://api.openai.com/v1",
        description="OpenAI uyumlu API adresi (`/chat/completions` öncesi); başka sağlayıcı için değişir",
    )
    openai_model: str = Field(
        default="gpt-4o-mini",
        description="OpenAI uyumlu sağlayıcının modeli; araç çağırmayı (function calling) desteklemeli",
    )
    llm_provider_order: str = Field(
        default="gemini,groq,openai",
        description="Sağlayıcı deneme sırası (virgülle): gemini, groq, openai. Anahtarı olmayan atlanır; "
        "yedek Gemini modelleri her zaman en sonda",
    )
    assistant_request_timeout_seconds: float = Field(
        default=10,
        gt=0,
        description="Tek bir model isteği için üst süre; toplam süre `ASSISTANT_TIMEOUT_SECONDS`'tır",
    )
    assistant_provider_cooldown_seconds: float = Field(
        default=60,
        ge=0,
        description="Hata veren model bu süre boyunca atlanır (bozuk modele her adımda süre harcanmasın); 0 = kapalı",
    )
    assistant_max_tool_rounds: int = Field(
        default=5, ge=1, description="Bir soruda modelin en fazla kaç tur araç çağırabileceği"
    )
    assistant_timeout_seconds: float = Field(
        default=20, gt=0, description="Asistan ya da analiz bu sürede bitmezse 504"
    )
    assistant_rate_limit_per_minute: int = Field(
        default=10, ge=1, description="Kullanıcı başına dakikadaki asistan sorusu; aşılırsa 429"
    )

    model_config = SettingsConfigDict(env_file=".env")


settings = Settings()
