"""Ajan hattının durumu (`GET /api/agents/status`).

Yalnızca gerçekten bilinen değerler doldurulur; bilinmeyen sayı `None` döner.
"""

import logging
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from time import monotonic

import httpx
from pydantic import BaseModel, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents import llm
from app.core.config import settings
from app.models import AnomalyEvent, EventAnalysis, Zone
from app.schemas.agent import (
    AgentState,
    AgentsStatus,
    CoordinatorAgent,
    CoordinatorStats,
    LastDecision,
    RegulationAgent,
    RegulationStats,
    WatcherAgent,
    WatcherStats,
)
from app.services.events import FACILITY_TZ

log = logging.getLogger(__name__)

HEALTH_TIMEOUT_SECONDS = 2.0
CAMERA_LIST_HEALTH_TIMEOUT_SECONDS = 0.5
HEALTH_CACHE_SECONDS = 5.0


class CameraHealth(BaseModel):
    camera_id: int
    online: bool
    fps: float


class DetectorHealth(BaseModel):
    cameras: list[CameraHealth]

    def online_by_camera(self) -> dict[int, bool]:
        return {camera.camera_id: camera.online for camera in self.cameras}


def _detector_base_url() -> str:
    return settings.detector_stream_url.strip().rstrip("/")


def health_client(timeout: float = HEALTH_TIMEOUT_SECONDS) -> httpx.Client:
    """Dedektörün `/health` ucuna bağlanan istemci. Testler sahte upstream için değiştirir."""
    return httpx.Client(timeout=timeout)


def fetch_detector_health(timeout: float = HEALTH_TIMEOUT_SECONDS) -> DetectorHealth | None:
    """Dedektörün kamera durumları; adres ayarlı değilse ya da okunamazsa `None`."""
    base = _detector_base_url()
    if not base:
        return None
    headers = {"X-API-Key": settings.detector_stream_key} if settings.detector_stream_key else {}
    try:
        with health_client(timeout) as client:
            response = client.get(f"{base}/health", headers=headers)
            response.raise_for_status()
        return DetectorHealth.model_validate_json(response.content)
    except (httpx.HTTPError, httpx.InvalidURL, ValidationError):
        log.info("Dedektör durumu okunamadı", exc_info=True)
        return None


@dataclass
class _CachedHealth:
    base_url: str
    value: DetectorHealth | None
    expires_at: float


_health_cache: _CachedHealth | None = None
_health_cache_lock = threading.Lock()


def cached_detector_health() -> DetectorHealth | None:
    """Kamera listesi için `/health`: kısa zaman aşımıyla okunur, `HEALTH_CACHE_SECONDS` saklanır.

    Okunamayan sonuç (`None`) da saklanır; dedektör kapalıyken her liste isteği zaman aşımını
    beklemez. Kilit, eşzamanlı isteklerin dedektöre aynı anda gitmesini önler. Önbellek adrese
    bağlıdır: `DETECTOR_STREAM_URL` değişirse yeniden okunur.
    """
    global _health_cache
    base = _detector_base_url()
    with _health_cache_lock:
        cached = _health_cache
        if cached is not None and cached.base_url == base and monotonic() < cached.expires_at:
            return cached.value
        value = fetch_detector_health(CAMERA_LIST_HEALTH_TIMEOUT_SECONDS)
        _health_cache = _CachedHealth(base, value, monotonic() + HEALTH_CACHE_SECONDS)
        return value


def clear_health_cache() -> None:
    global _health_cache
    with _health_cache_lock:
        _health_cache = None


def _watcher(db: Session, health: DetectorHealth | None) -> WatcherAgent:
    """Gözcü: en az bir kamera çevrimiçiyse `idle`, aksi ya da durum bilinmiyorsa `down`.

    `fps` çevrimiçi kameraların ortalaması. Dedektör kare başına süre bildirmediği için
    `ms_per_frame` her zaman `None`. Model, en son olayı üreten modeldir.
    """
    streams = fps = None
    if health is not None:
        online = [camera.fps for camera in health.cameras if camera.online]
        streams = len(online)
        fps = round(sum(online) / streams, 1) if online else None
    model = db.scalar(
        select(AnomalyEvent.model_version)
        .order_by(AnomalyEvent.created_at.desc(), AnomalyEvent.id.desc())
        .limit(1)
    )
    return WatcherAgent(
        state="idle" if streams else "down",
        model=model,
        stats=WatcherStats(streams=streams, fps=fps, ms_per_frame=None),
    )


def _decisions_today(db: Session) -> int:
    """Bugün (tesis saatiyle) kaydedilen olay analizi sayısı: koordinatörün kararı analizdir."""
    midnight = datetime.now(FACILITY_TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    return db.scalar(
        select(func.count())
        .select_from(EventAnalysis)
        .where(EventAnalysis.created_at >= midnight.astimezone(UTC))
    )


def _last_decision(db: Session) -> LastDecision | None:
    latest = db.scalar(
        select(EventAnalysis)
        .order_by(EventAnalysis.created_at.desc(), EventAnalysis.id.desc())
        .limit(1)
    )
    if latest is None:
        return None
    return LastDecision(event_id=latest.event_id, at=latest.created_at, total_ms=latest.total_ms)


def _coordinator_model() -> str | None:
    """Yapılandırılmış sağlayıcıların modeli, deneme sırasıyla; ilki ana, diğerleri parantez içinde.

    Gemini modeli önek almaz, diğerleri sağlayıcı adıyla yazılır. Örnekler:
    `gemini-3.5-flash (yedek: groq/openai/gpt-oss-120b)`, yalnızca Groq varsa
    `groq/openai/gpt-oss-120b`, OpenAI önde ise `openai/gpt-4o-mini (yedek: gemini-3.5-flash)`,
    hiçbiri yoksa `None`.
    """
    labels = [
        model if provider == "gemini" else f"{provider}/{model}"
        for provider, model in llm.configured_providers()
    ]
    if not labels:
        return None
    primary, *rest = labels
    return f"{primary} (yedek: {', '.join(rest)})" if rest else primary


def build_agents_status(db: Session) -> AgentsStatus:
    """Üç ajanın durumunu hat sırasıyla üretir.

    Mevzuat ve Koordinatör model sağlayıcısı kullanır: `GEMINI_API_KEY`, `GROQ_API_KEY` ve
    `OPENAI_API_KEY`'in üçü de boşsa `down`, en az biri doluysa `idle`. Anahtarın geçerliliği
    sınanmaz. `busy` henüz üretilmez. Kural sayısı mevzuat tablosu gelene kadar bilinmiyor.
    """
    llm_state: AgentState = "idle" if llm.configured() else "down"
    zones = db.scalar(select(func.count()).select_from(Zone).where(Zone.is_active))
    return AgentsStatus(
        agents=[
            _watcher(db, fetch_detector_health()),
            RegulationAgent(
                state=llm_state, model=None, stats=RegulationStats(rules=None, zones=zones)
            ),
            CoordinatorAgent(
                state=llm_state,
                model=_coordinator_model(),
                stats=CoordinatorStats(decisions_today=_decisions_today(db)),
            ),
        ],
        last_decision=_last_decision(db),
    )
