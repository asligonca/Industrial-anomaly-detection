"""Asistan, olay analizi ve ajan durumu şemaları.

Alan adları ve biçimler ön yüzdeki `types/agent.ts`, `types/agent-log.ts` ve
`types/event-analysis.ts` ile aynıdır.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.schemas.common import UtcDateTime

AgentName = Literal["watcher", "regulation", "coordinator"]
AgentState = Literal["idle", "busy", "down"]
NonEmptyText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class AssistantQuery(BaseModel):
    """`POST /api/assistant/query` gövdesi. Soru kırpılır, sonra 1–500 karakter olmalı."""

    query: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=500),
        Field(description="Operatörün sorusu, 1–500 karakter"),
    ]


class AssistantAction(BaseModel):
    """Asistanın önerdiği işlem; uygulanmaz, kullanıcı onaylarsa ön yüz durumu değiştirir."""

    type: Literal["acknowledge_alarm"]
    event_id: int


class AssistantResponse(BaseModel):
    """`POST /api/assistant/query` yanıtı."""

    answer: NonEmptyText
    actions: list[AssistantAction]


class AgentStep(BaseModel):
    """Bir ajanın analiz adımı; `at` adımın bittiği an."""

    agent: AgentName
    at: UtcDateTime
    text: NonEmptyText


class AnalysisResult(BaseModel):
    """`analyze_event`'in döndürmesi gereken biçim."""

    steps: Annotated[list[AgentStep], Field(min_length=1)]
    total_ms: Annotated[int, Field(ge=0)]


class EventAnalysisRead(BaseModel):
    """`GET /api/events/{id}/analysis` yanıtı."""

    model_config = ConfigDict(from_attributes=True)

    event_id: int
    steps: list[AgentStep]
    total_ms: int


class WatcherStats(BaseModel):
    streams: int | None
    fps: float | None
    ms_per_frame: float | None


class RegulationStats(BaseModel):
    rules: int | None
    zones: int | None


class CoordinatorStats(BaseModel):
    decisions_today: int | None


class WatcherAgent(BaseModel):
    name: Literal["watcher"] = "watcher"
    state: AgentState
    model: str | None
    stats: WatcherStats


class RegulationAgent(BaseModel):
    name: Literal["regulation"] = "regulation"
    state: AgentState
    model: str | None
    stats: RegulationStats


class CoordinatorAgent(BaseModel):
    name: Literal["coordinator"] = "coordinator"
    state: AgentState
    model: str | None
    stats: CoordinatorStats


class LastDecision(BaseModel):
    """En son kaydedilen olay analizi."""

    event_id: int
    at: UtcDateTime
    total_ms: int


class AgentsStatus(BaseModel):
    """`GET /api/agents/status` yanıtı. `agents` hat sırasıyla; bilinmeyen sayı `null`."""

    agents: list[WatcherAgent | RegulationAgent | CoordinatorAgent]
    last_decision: LastDecision | None
