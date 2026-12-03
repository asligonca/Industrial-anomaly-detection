from fastapi import APIRouter

from app.api.deps import CurrentUser, DbSession
from app.api.errors import UNAUTHORIZED_RESPONSE
from app.schemas.agent import AgentsStatus
from app.services.agent_status import build_agents_status

router = APIRouter(prefix="/agents", tags=["agents"], responses=UNAUTHORIZED_RESPONSE)


@router.get("/status", response_model=AgentsStatus, summary="Ajan hattının durumu")
def agents_status(db: DbSession, _user: CurrentUser):
    """Gözcü → İSG Mevzuat → Koordinatör durumu ve son karar. Bilinmeyen sayı `null`.

    Gözcü dedektörün `/health` ucundan okunur (`DETECTOR_STREAM_URL`, en fazla 2 sn);
    ulaşılamazsa `down`. Diğer ikisi `GEMINI_API_KEY` boşsa `down`. `decisions_today` bugün
    (İstanbul) kaydedilen olay analizi sayısı, `last_decision` en son kaydedilen analizdir.
    """
    return build_agents_status(db)
