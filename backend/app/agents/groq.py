"""Groq (OpenAI uyumlu API): ortak döngü `openai_compat`'ta, burada yalnızca adres ve anahtar.

Anahtar yalnızca `settings.groq_api_key`'dedir.
"""

from sqlalchemy.orm import Session

from app.agents import openai_compat
from app.agents.llm import ChatResult, Deadline

# Testler ve eski çağıranlar için: şema yardımcıları ve `httpx` buradan da erişilebilir
from app.agents.openai_compat import build_tools, clean_schema, httpx  # noqa: F401
from app.core.config import settings

URL = "https://api.groq.com/openai/v1/chat/completions"


def run(
    db: Session,
    model: str,
    system: str,
    query: str,
    deadline: Deadline,
    *,
    tools: bool = True,
) -> ChatResult:
    endpoint = openai_compat.Endpoint(name="Groq", url=URL, api_key=settings.groq_api_key)
    return openai_compat.run(endpoint, db, model, system, query, deadline, tools=tools)
