"""OpenAI uyumlu Chat Completions API'leri için ortak function calling döngüsü.

Groq, OpenAI ve aynı biçimi konuşan diğer sağlayıcılar (OpenRouter, Ollama, LM Studio, Azure
OpenAI'nin uyumlu ucu...) bu modülü kullanır; sağlayıcıyı yalnızca adres, anahtar ve model
belirler (`Endpoint`). `gemini.py` ile aynı akış: araç isteği gelirse `run_tool` çalışır, sonuç
modele döner. Yalnızca metaveri gider; anahtar yalnızca `settings`'tedir, loga yazılmaz.
"""

import json
import logging
from dataclasses import dataclass
from typing import Any

import httpx
from sqlalchemy.orm import Session

from app.agents.llm import ChatResult, Deadline, LLMError, LLMTimeout
from app.agents.tools import TOOLS, run_tool
from app.core.config import settings

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Endpoint:
    """Sağlayıcı: loglardaki adı, `/chat/completions` adresi ve anahtarı."""

    name: str
    url: str
    api_key: str


def chat_url(base_url: str) -> str:
    """`https://api.openai.com/v1` -> `https://api.openai.com/v1/chat/completions`."""
    return base_url.rstrip("/") + "/chat/completions"


def clean_schema(schema: Any, defs: dict[str, Any] | None = None) -> Any:
    """Pydantic şemasını sade JSON Schema'ya çevirir.

    `$ref`'leri açar, `anyOf: [X, null]` yapısını `X`'e indirir, `title` ve `default: null`
    alanlarını atar; bazı sağlayıcılar karmaşık şemaları reddeder.
    """
    if isinstance(schema, list):
        return [clean_schema(item, defs) for item in schema]
    if not isinstance(schema, dict):
        return schema
    if defs is None:
        defs = schema.get("$defs", {})
    if "$ref" in schema:
        return clean_schema(defs.get(schema["$ref"].rsplit("/", 1)[-1], {}), defs)
    options = schema.get("anyOf")
    if options:
        non_null = [o for o in options if o.get("type") != "null"]
        if len(non_null) == 1:
            merged = {k: v for k, v in schema.items() if k != "anyOf"}
            return clean_schema({**non_null[0], **merged}, defs)
    return {
        key: clean_schema(value, defs)
        for key, value in schema.items()
        if key not in ("$defs", "title") and not (key == "default" and value is None)
    }


def build_tools() -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": tool.name,
                "description": tool.description,
                "parameters": clean_schema(tool.input_model.model_json_schema(by_alias=True)),
            },
        }
        for tool in TOOLS.values()
    ]


def _post(endpoint: Endpoint, payload: dict[str, Any], deadline: Deadline) -> dict[str, Any]:
    timeout = deadline.request_timeout()
    label = endpoint.name
    try:
        response = httpx.post(
            endpoint.url,
            json=payload,
            headers={"Authorization": f"Bearer {endpoint.api_key}"},
            timeout=timeout,
        )
    except httpx.TimeoutException as exc:
        log.warning("%s zaman aşımı: model=%s", label, payload["model"])
        raise LLMTimeout(f"{label} zaman aşımı") from exc
    except httpx.HTTPError as exc:
        log.warning("%s bağlantı hatası: model=%s %s", label, payload["model"], type(exc).__name__)
        raise LLMError(f"{label} bağlantı hatası") from exc
    if response.status_code >= 400:
        # Hata gövdesi loglanmaz; yalnızca model adı ve durum kodu
        log.warning("%s hatası: model=%s kod=%s", label, payload["model"], response.status_code)
        if response.status_code in (408, 504):
            raise LLMTimeout(f"{label} zaman aşımı ({response.status_code})")
        raise LLMError(f"{label} hatası ({response.status_code})")
    try:
        return response.json()
    except ValueError as exc:
        raise LLMError(f"{label} yanıtı çözülemedi") from exc


def _message(endpoint: Endpoint, data: dict[str, Any]) -> dict[str, Any]:
    try:
        return data["choices"][0]["message"]
    except (KeyError, IndexError, TypeError) as exc:
        raise LLMError(f"{endpoint.name} yanıtı beklenmeyen biçimde") from exc


def _args(raw: str | None) -> dict[str, Any]:
    """Araç argümanları JSON metin gelir; bozuksa boş sözlük (araç hatayı kendisi bildirir)."""
    try:
        value = json.loads(raw or "{}")
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def run(
    endpoint: Endpoint,
    db: Session,
    model: str,
    system: str,
    query: str,
    deadline: Deadline,
    *,
    tools: bool = True,
) -> ChatResult:
    """Tek bir modelle konuşmayı baştan sona çalıştırır.

    Beklenmeyen hatalar (ör. beklenmedik biçimde JSON) `LLMError`'a çevrilir; böylece sıradaki
    sağlayıcı denenir. Loga yalnızca hata türü yazılır, metni yazılmaz.
    """
    try:
        return _converse(endpoint, db, model, system, query, deadline, tools=tools)
    except LLMError:
        raise
    except Exception as exc:
        log.warning(
            "%s yanıtı işlenemedi: model=%s tür=%s", endpoint.name, model, type(exc).__name__
        )
        raise LLMError(f"{endpoint.name} yanıtı işlenemedi ({type(exc).__name__})") from exc


def _converse(
    endpoint: Endpoint,
    db: Session,
    model: str,
    system: str,
    query: str,
    deadline: Deadline,
    *,
    tools: bool,
) -> ChatResult:
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system},
        {"role": "user", "content": query},
    ]
    base: dict[str, Any] = {"model": model, "temperature": 0.2}
    declarations = build_tools() if tools else []
    actions: list[dict[str, Any]] = []

    for _ in range(settings.assistant_max_tool_rounds if tools else 1):
        payload = {**base, "messages": messages}
        if declarations:
            payload |= {"tools": declarations, "tool_choice": "auto"}
        message = _message(endpoint, _post(endpoint, payload, deadline))
        calls = message.get("tool_calls") or []
        if not calls:
            return ChatResult(text=(message.get("content") or "").strip(), actions=actions)
        messages.append(
            {"role": "assistant", "content": message.get("content") or "", "tool_calls": calls}
        )
        for call in calls:
            fn = call.get("function") or {}
            result = run_tool(db, fn.get("name", ""), _args(fn.get("arguments")))
            action = result.get("action")
            if isinstance(action, dict) and action not in actions:
                actions.append(action)
            output = {"error": result["error"]} if "error" in result else {"output": result}
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call.get("id", ""),
                    "content": json.dumps(output, ensure_ascii=False, default=str),
                }
            )

    # Tur sınırı doldu: araç çağırmadan elindekilerden cevap yazdır
    payload = {**base, "messages": messages, "tools": declarations, "tool_choice": "none"}
    message = _message(endpoint, _post(endpoint, payload, deadline))
    return ChatResult(text=(message.get("content") or "").strip(), actions=actions)
