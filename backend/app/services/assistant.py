"""Asistan ve olay analizi: süre sınırı, hata çevirme ve kayıt.

Yanıtı üreten fonksiyonlar `app/agents/assistant.py`'dedir; burası onları çağırır.
"""

import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any, TypeVar

from fastapi import HTTPException, status
from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.agents import assistant
from app.core.config import settings
from app.core.logging import safe_exception_message
from app.models import AgentLog, AnomalyEvent, EventAnalysis, User
from app.schemas.agent import AnalysisResult, AssistantResponse

log = logging.getLogger(__name__)

MAX_PARALLEL_CALLS = 8
_executor = ThreadPoolExecutor(max_workers=MAX_PARALLEL_CALLS, thread_name_prefix="assistant")

T = TypeVar("T")
Schema = TypeVar("Schema", bound=BaseModel)


def run_with_deadline(db: Session, task: Callable[[Session], T]) -> T:
    """`task`'ı ayrı thread'de, kendi oturumuyla çalıştırır; süre dolarsa `TimeoutError`.

    İsteğin oturumu önce commit edilir: yanıt beklenirken DB bağlantısı tutulmaz. Süre
    dolduğunda çalışan thread durdurulamaz; kendi oturumuyla bitene kadar sürer ve sonucu
    atılır. Henüz başlamamış görev iptal edilir. Süreye havuzda sıra bekleme de dahildir.
    """
    bind = db.get_bind()
    db.commit()

    def work() -> T:
        with Session(bind) as worker_db:
            return task(worker_db)

    future = _executor.submit(work)
    try:
        return future.result(timeout=settings.assistant_timeout_seconds)
    except TimeoutError:
        future.cancel()
        raise


def call_agent(
    db: Session,
    task: Callable[[Session], Any],
    schema: type[Schema],
    *,
    sensitive: tuple[str, ...] = (),
) -> Schema:
    """Ajan fonksiyonunu süre sınırıyla çağırır ve dönüşünü şemayla doğrular.

    `AssistantUnavailable` ya da biçime uymayan dönüş 503, süre aşımı 504. Doğrulama
    hatasında loga yalnızca alan ve hata türü yazılır, model çıktısı yazılmaz.
    `AssistantUnavailable` metni bir anahtar ya da `sensitive` içindeki bir değer (soru metni)
    içeriyorsa loga yalnızca exception türü yazılır.
    """
    try:
        raw = run_with_deadline(db, task)
    except assistant.AssistantUnavailable as exc:
        log.warning("Asistan kullanılamıyor: %s", safe_exception_message(exc, *sensitive))
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Asistan şu anda kullanılamıyor")
    except TimeoutError:
        log.warning("Asistan %s saniyede yanıt vermedi", settings.assistant_timeout_seconds)
        raise HTTPException(status.HTTP_504_GATEWAY_TIMEOUT, "Asistan zamanında yanıt vermedi")
    try:
        return schema.model_validate(raw)
    except ValidationError as exc:
        problems = [(error["loc"], error["type"]) for error in exc.errors(include_input=False)]
        log.warning("Asistan beklenmeyen biçimde yanıt döndü: %s", problems)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Asistan şu anda kullanılamıyor")


def ask_assistant(db: Session, user: User, query: str) -> AssistantResponse:
    """Soruyu asistana iletir; başarılı yanıtı `agent_logs`'a yazar."""
    user_id = user.id
    response = call_agent(
        db,
        lambda worker_db: assistant.answer_query(worker_db, worker_db.get(User, user_id), query),
        AssistantResponse,
        sensitive=(query,),
    )
    db.add(AgentLog(user_id=user_id, query=query, response=response.answer))
    db.commit()
    return response


def find_analysis(db: Session, event_id: int) -> EventAnalysis | None:
    return db.scalar(select(EventAnalysis).where(EventAnalysis.event_id == event_id))


def get_or_create_analysis(db: Session, event_id: int) -> EventAnalysis:
    """Kayıtlı analizi döner; yoksa `analyze_event` ile üretip kaydeder. Olay yoksa 404.

    Aynı olay için eş zamanlı iki istek analiz üretirse ikinci kayıt unique kısıtına takılır;
    çakışma yakalanır ve ilk kaydedilen döner.
    """
    if db.get(AnomalyEvent, event_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Olay bulunamadı")
    existing = find_analysis(db, event_id)
    if existing is not None:
        return existing
    result = call_agent(
        db,
        lambda worker_db: assistant.analyze_event(worker_db, worker_db.get(AnomalyEvent, event_id)),
        AnalysisResult,
    )
    record = EventAnalysis(event_id=event_id, **result.model_dump(mode="json"))
    db.add(record)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = find_analysis(db, event_id)
        if existing is None:
            raise
        return existing
    return record
