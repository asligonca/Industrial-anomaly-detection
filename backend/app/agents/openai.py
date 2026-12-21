"""OpenAI ya da OpenAI uyumlu herhangi bir sağlayıcı (adres `OPENAI_BASE_URL` ile değişir).

Varsayılan adres `https://api.openai.com/v1`. Aynı biçimi konuşan başka bir servis (OpenRouter,
Ollama, LM Studio, DeepSeek...) için yalnızca `OPENAI_BASE_URL`, `OPENAI_API_KEY` ve
`OPENAI_MODEL` değişir; kod değişmez. Anahtar yalnızca `settings.openai_api_key`'dedir.
"""

from sqlalchemy.orm import Session

from app.agents import openai_compat
from app.agents.llm import ChatResult, Deadline
from app.core.config import settings


def run(
    db: Session,
    model: str,
    system: str,
    query: str,
    deadline: Deadline,
    *,
    tools: bool = True,
) -> ChatResult:
    endpoint = openai_compat.Endpoint(
        name="OpenAI",
        url=openai_compat.chat_url(settings.openai_base_url),
        api_key=settings.openai_api_key,
    )
    return openai_compat.run(endpoint, db, model, system, query, deadline, tools=tools)
