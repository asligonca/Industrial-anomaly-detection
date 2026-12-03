from fastapi import APIRouter, HTTPException, status

from app.api.deps import CurrentUser, DbSession
from app.api.errors import ASSISTANT_RESPONSES, UNAUTHORIZED_RESPONSE
from app.core.config import settings
from app.schemas.agent import AssistantQuery, AssistantResponse
from app.services.assistant import ask_assistant
from app.services.rate_limit import assistant_limiter

router = APIRouter(prefix="/assistant", tags=["assistant"], responses=UNAUTHORIZED_RESPONSE)


@router.post(
    "/query",
    response_model=AssistantResponse,
    summary="Asistana soru sor",
    responses={
        **ASSISTANT_RESPONSES,
        429: {"description": "Dakikalık soru sınırı aşıldı; `Retry-After` beklenecek saniye"},
    },
)
def query_assistant(payload: AssistantQuery, db: DbSession, user: CurrentUser):
    """Giriş yapmış herkes sorabilir; yanıt `{answer, actions}`.

    `actions` yalnızca öneridir: hiçbir şey değiştirmez, kullanıcı onaylarsa ön yüz
    `PATCH /api/events/{id}/status` çağırır. Başarılı yanıtlar `agent_logs`'a yazılır.

    Sınır kullanıcı başına, son 60 saniyede `ASSISTANT_RATE_LIMIT_PER_MINUTE` sorudur; 503 ya
    da 504 ile biten sorular da sayılır, 422 sayılmaz. Sayaç bellek içidir (tek süreç).
    """
    retry_after = assistant_limiter.hit(user.id, settings.assistant_rate_limit_per_minute)
    if retry_after is not None:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"Çok fazla soru sordunuz; {retry_after} saniye sonra tekrar deneyin",
            headers={"Retry-After": str(retry_after)},
        )
    return ask_assistant(db, user, payload.query)
