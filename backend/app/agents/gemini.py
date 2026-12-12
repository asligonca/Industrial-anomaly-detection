"""Gemini ile function calling döngüsü.

Kullanıcı sorusu modele gider; model bir araç isterse `run_tool` çalışır, sonuç modele geri
verilir; model düz metin verene kadar sürer. Araçlar yalnızca okur. `acknowledge_alarm`
önerileri `actions` listesinde toplanır, durumu değiştirmez.

Modele yalnızca metaveri (araç çıktıları) gider; görüntü gitmez.
"""

import logging
from typing import Any

import httpx
import httpx2
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from sqlalchemy.orm import Session

from app.agents.llm import ChatResult, Deadline, LLMError, LLMTimeout
from app.agents.tools import TOOLS, run_tool
from app.core.config import settings

log = logging.getLogger(__name__)

_client: genai.Client | None = None


def get_client() -> genai.Client:
    """Gemini istemcisi (tembel, tek örnek). Süre her istekte ayrıca verilir."""
    global _client
    if _client is None:
        _client = genai.Client(api_key=settings.gemini_api_key)
    return _client


def build_declarations() -> list[types.FunctionDeclaration]:
    """`TOOLS` kayıt defterinden Gemini function declaration'ları üretir."""
    return [
        types.FunctionDeclaration(
            name=tool.name,
            description=tool.description,
            parameters_json_schema=tool.input_model.model_json_schema(by_alias=True),
        )
        for tool in TOOLS.values()
    ]


def _thinking_config() -> types.ThinkingConfig | None:
    level = settings.gemini_thinking_level
    if not level:
        return None
    return types.ThinkingConfig(thinking_level=types.ThinkingLevel[level.upper()])


def _generate(
    model: str,
    system: str,
    contents: list[types.Content],
    deadline: Deadline,
    *,
    declarations: list[types.FunctionDeclaration],
    allow_calls: bool,
) -> types.GenerateContentResponse:
    timeout_ms = int(deadline.request_timeout() * 1000)
    config = types.GenerateContentConfig(
        system_instruction=system,
        thinking_config=_thinking_config(),
        http_options=types.HttpOptions(timeout=timeout_ms),
        tools=[types.Tool(function_declarations=declarations)] if declarations else None,
        # Araçları kendimiz çalıştırıyoruz (veritabanı oturumu bizde)
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        tool_config=None
        if allow_calls or not declarations
        else types.ToolConfig(
            function_calling_config=types.FunctionCallingConfig(
                mode=types.FunctionCallingConfigMode.NONE
            )
        ),
    )
    try:
        return get_client().models.generate_content(model=model, contents=contents, config=config)
    except genai_errors.APIError as exc:
        # Hata gövdesi loglanmaz; yalnızca model adı ve durum kodu
        log.warning("Gemini hatası: model=%s kod=%s", model, exc.code)
        if exc.code in (408, 504):
            raise LLMTimeout(f"Gemini zaman aşımı ({exc.code})") from exc
        raise LLMError(f"Gemini hatası ({exc.code})") from exc
    except (httpx.TimeoutException, httpx2.TimeoutException) as exc:
        log.warning("Gemini zaman aşımı: model=%s", model)
        raise LLMTimeout("Gemini zaman aşımı") from exc
    except (httpx.HTTPError, httpx2.HTTPError) as exc:
        log.warning("Gemini bağlantı hatası: model=%s %s", model, type(exc).__name__)
        raise LLMError("Gemini bağlantı hatası") from exc


def _content(response: types.GenerateContentResponse, model: str) -> types.Content:
    """Yanıtın ilk adayının içeriği; aday yoksa (ör. içerik filtresi) ya da boşsa `LLMError`."""
    candidates = response.candidates or []
    content = candidates[0].content if candidates else None
    if content is None:
        log.warning("Gemini aday döndürmedi: model=%s", model)
        raise LLMError("Gemini aday döndürmedi")
    return content


def _collect_action(result: dict[str, Any], actions: list[dict[str, Any]]) -> None:
    action = result.get("action")
    if isinstance(action, dict) and action not in actions:
        actions.append(action)


def run(
    db: Session,
    model: str,
    system: str,
    query: str,
    deadline: Deadline,
    *,
    tools: bool = True,
) -> ChatResult:
    """Tek bir modelle konuşmayı baştan sona çalıştırır.

    Beklenmeyen hatalar (ör. biçimi farklı bir yanıt) `LLMError`'a çevrilir; böylece sıradaki
    sağlayıcı denenir. Loga yalnızca hata türü yazılır, metni yazılmaz.
    """
    try:
        return _converse(db, model, system, query, deadline, tools=tools)
    except LLMError:
        raise
    except Exception as exc:
        log.warning("Gemini yanıtı işlenemedi: model=%s tür=%s", model, type(exc).__name__)
        raise LLMError(f"Gemini yanıtı işlenemedi ({type(exc).__name__})") from exc


def _converse(
    db: Session,
    model: str,
    system: str,
    query: str,
    deadline: Deadline,
    *,
    tools: bool,
) -> ChatResult:
    declarations = build_declarations() if tools else []
    contents: list[types.Content] = [types.Content(role="user", parts=[types.Part(text=query)])]
    actions: list[dict[str, Any]] = []

    for _ in range(settings.assistant_max_tool_rounds if tools else 1):
        response = _generate(
            model, system, contents, deadline, declarations=declarations, allow_calls=True
        )
        content = _content(response, model)
        calls = response.function_calls or []
        if not calls:
            return ChatResult(text=(response.text or "").strip(), actions=actions)
        # Modelin kendi içeriğini aynen geri ekle (düşünme imzaları korunur)
        contents.append(content)
        parts = []
        for call in calls:
            result = run_tool(db, call.name, dict(call.args or {}))
            _collect_action(result, actions)
            payload = {"error": result["error"]} if "error" in result else {"output": result}
            parts.append(types.Part.from_function_response(name=call.name, response=payload))
        contents.append(types.Content(role="user", parts=parts))

    # Tur sınırı doldu: araç çağırmadan elindekilerden cevap yazdır
    response = _generate(
        model, system, contents, deadline, declarations=declarations, allow_calls=False
    )
    _content(response, model)
    return ChatResult(text=(response.text or "").strip(), actions=actions)
