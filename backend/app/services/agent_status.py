"""Ajan hattının durumu (`GET /api/agents/status`).

Yalnızca gerçekten bilinen değerler doldurulur; bilinmeyen sayı `None` döner.
"""

import logging
from datetime import UTC, datetime

import httpx
from pydantic import BaseModel, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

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


class CameraHealth(BaseModel):
    online: bool
    fps: float


class DetectorHealth(BaseModel):
    cameras: list[CameraHealth]


def health_client() -> httpx.Client:
    """Dedektörün `/health` ucuna bağlanan istemci. Testler sahte upstream için değiştirir."""
    return httpx.Client(timeout=HEALTH_TIMEOUT_SECONDS)


def fetch_detector_health() -> DetectorHealth | None:
    """Dedektörün kamera durumları; adres ayarlı değilse ya da okunamazsa `None`."""
    base = settings.detector_stream_url.strip().rstrip("/")
    if not base:
        return None
    headers = {"X-API-Key": settings.detector_stream_key} if settings.detector_stream_key else {}
    try:
        with health_client() as client:
            response = client.get(f"{base}/health", headers=headers)
            response.raise_for_status()
        return DetectorHealth.model_validate_json(response.content)
    except (httpx.HTTPError, httpx.InvalidURL, ValidationError):
        log.info("Dedektör durumu okunamadı", exc_info=True)
        return None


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


def build_agents_status(db: Session) -> AgentsStatus:
    """Üç ajanın durumunu hat sırasıyla üretir.

    Mevzuat ve Koordinatör Gemini kullanır: `GEMINI_API_KEY` boşsa `down`. Anahtarın
    geçerliliği sınanmaz. `busy` henüz üretilmez. Kural sayısı mevzuat tablosu gelene
    kadar bilinmiyor.
    """
    has_key = bool(settings.gemini_api_key.strip())
    llm_state: AgentState = "idle" if has_key else "down"
    zones = db.scalar(select(func.count()).select_from(Zone).where(Zone.is_active))
    return AgentsStatus(
        agents=[
            _watcher(db, fetch_detector_health()),
            RegulationAgent(
                state=llm_state, model=None, stats=RegulationStats(rules=None, zones=zones)
            ),
            CoordinatorAgent(
                state=llm_state,
                model=settings.gemini_model if has_key else None,
                stats=CoordinatorStats(decisions_today=_decisions_today(db)),
            ),
        ],
        last_decision=_last_decision(db),
    )
