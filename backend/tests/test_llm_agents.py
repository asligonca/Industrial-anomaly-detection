"""Asistan ve analiz fonksiyonları: sahte Gemini istemcisi ve sahte Groq HTTP ile.

Gerçek model çağrısı yapılmaz. Gemini'nin dönüşleri `SimpleNamespace` ile taklit edilir.
"""

import json
import logging
import sys
import time
from datetime import UTC, datetime
from types import SimpleNamespace

import httpx
import httpx2
import pytest
from google.genai import errors as genai_errors
from google.genai import types

from app.agents import assistant, gemini, groq, llm, openai_compat, regulation
from app.agents.assistant import AssistantUnavailable
from app.core.config import settings
from app.models import AnomalyEvent, Camera
from app.models.enums import EventSeverity, EventStatus, EventType


@pytest.fixture(autouse=True)
def configured(monkeypatch):
    llm.reset_cooldowns()
    monkeypatch.setattr(settings, "assistant_provider_cooldown_seconds", 60)
    monkeypatch.setattr(settings, "gemini_api_key", "test-gemini")
    monkeypatch.setattr(settings, "gemini_model", "ana-model")
    monkeypatch.setattr(settings, "gemini_fallback_models", "")
    monkeypatch.setattr(settings, "groq_api_key", "")
    monkeypatch.setattr(settings, "openai_api_key", "")
    monkeypatch.setattr(settings, "openai_base_url", "https://api.openai.com/v1")
    monkeypatch.setattr(settings, "openai_model", "openai-model")
    monkeypatch.setattr(settings, "llm_provider_order", "gemini,groq,openai")
    monkeypatch.setattr(settings, "assistant_timeout_seconds", 20)
    monkeypatch.setattr(settings, "assistant_request_timeout_seconds", 10)


@pytest.fixture
def event(db_session) -> AnomalyEvent:
    camera = Camera(name="Kimyasal Depo", area="Depo")
    db_session.add(camera)
    db_session.flush()
    new_event = AnomalyEvent(
        camera_id=camera.id,
        type=EventType.no_helmet,
        severity=EventSeverity.high,
        confidence=0.91,
        bbox=[0.1, 0.2, 0.3, 0.4],
        model_version="v1",
        status=EventStatus.new,
        created_at=datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
    )
    db_session.add(new_event)
    db_session.commit()
    return new_event


# ---------- sahte Gemini ----------


def text_reply(text):
    content = types.Content(role="model", parts=[types.Part(text=text)])
    return SimpleNamespace(
        function_calls=None, text=text, candidates=[SimpleNamespace(content=content)]
    )


def call_reply(name, args):
    call = SimpleNamespace(name=name, args=args)
    content = types.Content(
        role="model", parts=[types.Part.from_function_call(name=name, args=args)]
    )
    return SimpleNamespace(
        function_calls=[call], text=None, candidates=[SimpleNamespace(content=content)]
    )


class FakeGemini:
    """`client.models.generate_content` taklidi: sırayla verilen yanıtları ya da hatayı döner."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []
        self.models = self

    def generate_content(self, *, model, contents, config):
        self.calls.append(SimpleNamespace(model=model, contents=list(contents), config=config))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def use_gemini(monkeypatch, fake):
    monkeypatch.setattr(gemini, "get_client", lambda: fake)
    return fake


def api_error(code):
    return genai_errors.APIError(code, {"error": {"message": "gizli-ayrinti"}})


# ---------- answer_query: Gemini ----------


def test_plain_answer(db_session, operator_user, monkeypatch):
    fake = use_gemini(monkeypatch, FakeGemini(text_reply("  Merhaba.  ")))

    result = assistant.answer_query(db_session, operator_user, "selam")

    assert result == {"answer": "Merhaba.", "actions": []}
    config = fake.calls[0].config
    assert fake.calls[0].model == "ana-model"
    assert "Şu an (İstanbul saati)" in config.system_instruction
    assert {d.name for d in config.tools[0].function_declarations} == {
        "get_events",
        "get_event_summary",
        "get_camera_status",
        "acknowledge_alarm",
    }
    assert config.automatic_function_calling.disable is True


def test_tool_loop_returns_action_from_tool_result(db_session, operator_user, event, monkeypatch):
    fake = use_gemini(
        monkeypatch,
        FakeGemini(
            call_reply("acknowledge_alarm", {"event_id": event.id}),
            text_reply("İnceleme önerisi hazırladım."),
        ),
    )

    result = assistant.answer_query(db_session, operator_user, "incele")

    assert result["actions"] == [{"type": "acknowledge_alarm", "event_id": event.id}]
    assert result["answer"] == "İnceleme önerisi hazırladım."
    # araç sonucu ikinci istekte modele geri verildi
    last_part = fake.calls[1].contents[-1].parts[0]
    assert last_part.function_response.name == "acknowledge_alarm"
    assert "output" in last_part.function_response.response
    # veritabanı değişmedi
    db_session.refresh(event)
    assert event.status == EventStatus.new


def test_tool_error_is_returned_to_model_without_action(db_session, operator_user, monkeypatch):
    fake = use_gemini(
        monkeypatch,
        FakeGemini(call_reply("acknowledge_alarm", {"event_id": 9999}), text_reply("Olay yok.")),
    )

    result = assistant.answer_query(db_session, operator_user, "OLY-9999")

    assert result == {"answer": "Olay yok.", "actions": []}
    response = fake.calls[1].contents[-1].parts[0].function_response.response
    assert "bulunamadı" in response["error"]


def test_duplicate_actions_are_collapsed(db_session, operator_user, event, monkeypatch):
    use_gemini(
        monkeypatch,
        FakeGemini(
            call_reply("acknowledge_alarm", {"event_id": event.id}),
            call_reply("acknowledge_alarm", {"event_id": event.id}),
            text_reply("Tamam."),
        ),
    )

    result = assistant.answer_query(db_session, operator_user, "incele")

    assert len(result["actions"]) == 1


def test_round_limit_forces_text_answer(db_session, operator_user, monkeypatch):
    monkeypatch.setattr(settings, "assistant_max_tool_rounds", 2)
    fake = use_gemini(
        monkeypatch,
        FakeGemini(
            call_reply("get_camera_status", {}),
            call_reply("get_camera_status", {}),
            text_reply("Özet."),
        ),
    )

    result = assistant.answer_query(db_session, operator_user, "kameralar")

    assert result["answer"] == "Özet."
    mode = fake.calls[2].config.tool_config.function_calling_config.mode
    assert mode == types.FunctionCallingConfigMode.NONE


def test_empty_model_text_uses_default_answer(db_session, operator_user, monkeypatch):
    use_gemini(monkeypatch, FakeGemini(text_reply("  ")))

    result = assistant.answer_query(db_session, operator_user, "x")

    assert result["answer"] == assistant.NO_ANSWER_TEXT


def test_every_request_gets_a_timeout(db_session, operator_user, monkeypatch):
    monkeypatch.setattr(settings, "assistant_request_timeout_seconds", 3)
    fake = use_gemini(monkeypatch, FakeGemini(text_reply("Tamam.")))

    assistant.answer_query(db_session, operator_user, "x")

    assert fake.calls[0].config.http_options.timeout <= 3000


def test_no_keys_is_unavailable(db_session, operator_user, monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "")

    with pytest.raises(AssistantUnavailable):
        assistant.answer_query(db_session, operator_user, "x")


# ---------- hata eşleme ve yedekler ----------


@pytest.mark.parametrize("code", [400, 401, 404, 429, 500, 503])
def test_api_errors_are_unavailable_without_leaking(db_session, operator_user, monkeypatch, code):
    use_gemini(monkeypatch, FakeGemini(api_error(code)))

    with pytest.raises(AssistantUnavailable) as info:
        assistant.answer_query(db_session, operator_user, "x")

    assert "gizli-ayrinti" not in str(info.value)


@pytest.mark.parametrize("code", [408, 504])
def test_gateway_timeouts_become_timeout_error(db_session, operator_user, monkeypatch, code):
    use_gemini(monkeypatch, FakeGemini(api_error(code)))

    with pytest.raises(TimeoutError):
        assistant.answer_query(db_session, operator_user, "x")


def test_httpx_timeout_becomes_timeout_error(db_session, operator_user, monkeypatch):
    use_gemini(monkeypatch, FakeGemini(httpx.ReadTimeout("yavaş")))

    with pytest.raises(TimeoutError):
        assistant.answer_query(db_session, operator_user, "x")


def test_connection_error_is_unavailable(db_session, operator_user, monkeypatch):
    use_gemini(monkeypatch, FakeGemini(httpx.ConnectError("yok")))

    with pytest.raises(AssistantUnavailable):
        assistant.answer_query(db_session, operator_user, "x")


def test_fallback_gemini_model_is_tried(db_session, operator_user, monkeypatch):
    monkeypatch.setattr(settings, "gemini_fallback_models", "ana-model, yedek-1, yedek-2")
    fake = use_gemini(monkeypatch, FakeGemini(api_error(503), api_error(503), text_reply("Yedek.")))

    result = assistant.answer_query(db_session, operator_user, "x")

    assert result["answer"] == "Yedek."
    # ana model tekrar denenmez; sıra: ana, yedek-1, yedek-2
    assert [c.model for c in fake.calls] == ["ana-model", "yedek-1", "yedek-2"]


def test_exhausted_deadline_is_timeout(db_session, operator_user, monkeypatch):
    monkeypatch.setattr(settings, "assistant_timeout_seconds", 0.1)
    fake = use_gemini(monkeypatch, FakeGemini(text_reply("Geç kalındı.")))
    monkeypatch.setattr(llm, "new_deadline", lambda: llm.Deadline(0))

    with pytest.raises(TimeoutError):
        assistant.answer_query(db_session, operator_user, "x")

    assert fake.calls == []  # süre yokken model çağrılmaz


# ---------- Groq ----------


def groq_reply(content=None, tool_calls=None):
    message = {"role": "assistant", "content": content}
    if tool_calls:
        message["tool_calls"] = tool_calls
    return httpx.Response(200, json={"choices": [{"message": message}]})


def groq_call(name, args, call_id="c1"):
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(args)},
    }


def use_groq(monkeypatch, handler):
    """`httpx.post`'u sahte taşıyıcıya bağlar; istekleri `seen` listesine yazar."""
    seen = []

    def post(url, *, json, headers, timeout):
        seen.append(SimpleNamespace(url=url, body=json, headers=headers, timeout=timeout))
        return handler(len(seen), json)

    monkeypatch.setattr(groq.httpx, "post", post)
    return seen


def test_groq_is_second_after_gemini_fails(db_session, operator_user, monkeypatch):
    monkeypatch.setattr(settings, "groq_api_key", "test-groq")
    monkeypatch.setattr(settings, "groq_model", "groq-model")
    monkeypatch.setattr(settings, "gemini_fallback_models", "yedek-gemini")
    fake = use_gemini(monkeypatch, FakeGemini(api_error(503)))
    seen = use_groq(monkeypatch, lambda n, body: groq_reply("Groq cevabı."))

    result = assistant.answer_query(db_session, operator_user, "x")

    assert result["answer"] == "Groq cevabı."
    assert [c.model for c in fake.calls] == ["ana-model"]  # Groq çalışınca Gemini yedeğine inmez
    assert seen[0].headers["Authorization"] == "Bearer test-groq"
    assert seen[0].body["model"] == "groq-model"


def test_groq_only_setup(db_session, operator_user, monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "")
    monkeypatch.setattr(settings, "groq_api_key", "test-groq")
    use_groq(monkeypatch, lambda n, body: groq_reply("Yalnızca Groq."))

    assert assistant.answer_query(db_session, operator_user, "x")["answer"] == "Yalnızca Groq."


def test_groq_tool_loop_and_action(db_session, operator_user, event, monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "")
    monkeypatch.setattr(settings, "groq_api_key", "test-groq")

    def handler(n, body):
        if n == 1:
            return groq_reply(tool_calls=[groq_call("acknowledge_alarm", {"event_id": event.id})])
        return groq_reply("Öneri hazır.")

    seen = use_groq(monkeypatch, handler)

    result = assistant.answer_query(db_session, operator_user, "incele")

    assert result["actions"] == [{"type": "acknowledge_alarm", "event_id": event.id}]
    tool_message = seen[1].body["messages"][-1]
    assert tool_message["role"] == "tool" and tool_message["tool_call_id"] == "c1"
    assert "output" in json.loads(tool_message["content"])


def test_groq_bad_arguments_become_tool_error(db_session, operator_user, monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "")
    monkeypatch.setattr(settings, "groq_api_key", "test-groq")
    bad = {"id": "c", "type": "function", "function": {"name": "get_event_summary", "arguments": "{x"}}

    def handler(n, body):
        return groq_reply(tool_calls=[bad]) if n == 1 else groq_reply("Bilgi alınamadı.")

    seen = use_groq(monkeypatch, handler)

    assistant.answer_query(db_session, operator_user, "özet")

    assert "error" in json.loads(seen[1].body["messages"][-1]["content"])


@pytest.mark.parametrize("status", [400, 401, 404, 429, 500, 503])
def test_groq_errors_are_unavailable(db_session, operator_user, monkeypatch, status):
    monkeypatch.setattr(settings, "gemini_api_key", "")
    monkeypatch.setattr(settings, "groq_api_key", "test-groq")
    use_groq(monkeypatch, lambda n, body: httpx.Response(status, json={"error": "gizli-ayrinti"}))

    with pytest.raises(AssistantUnavailable) as info:
        assistant.answer_query(db_session, operator_user, "x")

    assert "gizli-ayrinti" not in str(info.value)


def test_groq_timeout_is_timeout_error(db_session, operator_user, monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "")
    monkeypatch.setattr(settings, "groq_api_key", "test-groq")

    def handler(n, body):
        raise httpx.ReadTimeout("yavaş")

    use_groq(monkeypatch, handler)

    with pytest.raises(TimeoutError):
        assistant.answer_query(db_session, operator_user, "x")


# ---------- OpenAI uyumlu ----------


def test_openai_is_tried_after_gemini_fails(db_session, operator_user, monkeypatch):
    monkeypatch.setattr(settings, "openai_api_key", "test-openai")
    fake = use_gemini(monkeypatch, FakeGemini(api_error(503)))
    seen = use_groq(monkeypatch, lambda n, body: groq_reply("OpenAI cevabı."))

    result = assistant.answer_query(db_session, operator_user, "x")

    assert result["answer"] == "OpenAI cevabı."
    assert [c.model for c in fake.calls] == ["ana-model"]
    assert seen[0].url == "https://api.openai.com/v1/chat/completions"
    assert seen[0].headers["Authorization"] == "Bearer test-openai"
    assert seen[0].body["model"] == "openai-model"


def test_provider_order_puts_openai_first(db_session, operator_user, monkeypatch):
    monkeypatch.setattr(settings, "openai_api_key", "test-openai")
    monkeypatch.setattr(settings, "llm_provider_order", "openai, gemini")
    fake = use_gemini(monkeypatch, FakeGemini(text_reply("Gemini cevabı.")))
    use_groq(monkeypatch, lambda n, body: groq_reply("OpenAI cevabı."))

    assert assistant.answer_query(db_session, operator_user, "x")["answer"] == "OpenAI cevabı."
    assert fake.calls == []  # OpenAI yanıt verince Gemini'ye hiç gidilmez


def test_openai_base_url_points_to_any_compatible_provider(
    db_session, operator_user, monkeypatch
):
    monkeypatch.setattr(settings, "gemini_api_key", "")
    monkeypatch.setattr(settings, "openai_api_key", "yerel")
    monkeypatch.setattr(settings, "openai_base_url", "http://localhost:11434/v1/")
    monkeypatch.setattr(settings, "openai_model", "llama3.1")
    seen = use_groq(monkeypatch, lambda n, body: groq_reply("Yerel model."))

    assert assistant.answer_query(db_session, operator_user, "x")["answer"] == "Yerel model."
    assert seen[0].url == "http://localhost:11434/v1/chat/completions"
    assert seen[0].body["model"] == "llama3.1"


def test_openai_key_alone_is_configured(monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "")
    assert not llm.configured()
    monkeypatch.setattr(settings, "openai_api_key", "test-openai")
    assert llm.configured()
    assert llm.attempts() == [("openai", "openai-model")]


def test_provider_order_ignores_unknown_and_appends_missing(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider_order", "OpenAI, bilinmeyen, openai")
    assert llm.provider_order() == ["openai", "gemini", "groq"]


def test_openai_chat_url():
    assert openai_compat.chat_url("https://api.openai.com/v1/") == (
        "https://api.openai.com/v1/chat/completions"
    )


def test_groq_tool_schemas_are_flat():
    tools = {t["function"]["name"]: t["function"]["parameters"] for t in groq.build_tools()}
    text = json.dumps(tools["get_events"])

    assert "$ref" not in text and "$defs" not in text and "anyOf" not in text
    assert tools["get_events"]["properties"]["since_minutes"]["type"] == "integer"
    assert tools["get_event_summary"]["required"] == ["event_id"]


# ---------- beklenmeyen yanıtlar ve SDK hataları ----------

SECRET_DETAIL = "gizli-ayrinti"


class BrokenReply:
    """Herhangi bir alanı okunduğunda beklenmeyen hata veren Gemini yanıtı."""

    def __getattr__(self, name):
        raise ValueError(SECRET_DETAIL)


def no_candidates():
    return SimpleNamespace(function_calls=None, text=None, candidates=[])


def empty_content():
    return SimpleNamespace(function_calls=None, text=None, candidates=[SimpleNamespace(content=None)])


def call_without_candidate():
    call = SimpleNamespace(name="get_camera_status", args={})
    return SimpleNamespace(function_calls=[call], text=None, candidates=[])


BAD_GEMINI_REPLIES = [no_candidates, empty_content, call_without_candidate, BrokenReply]

BAD_GROQ_BODIES = [
    {"choices": [{"message": "metin"}]},
    {"choices": [{"message": {"content": 5}}]},
    {"choices": [{"message": {"tool_calls": [1]}}]},
    {"choices": []},
    [],
]


def use_groq_key(monkeypatch):
    monkeypatch.setattr(settings, "groq_api_key", "test-groq")
    monkeypatch.setattr(settings, "groq_model", "groq-model")


@pytest.mark.parametrize("reply", BAD_GEMINI_REPLIES)
def test_bad_gemini_reply_falls_back_to_groq(db_session, operator_user, monkeypatch, reply):
    use_groq_key(monkeypatch)
    use_gemini(monkeypatch, FakeGemini(reply()))
    seen = use_groq(monkeypatch, lambda n, body: groq_reply("Groq cevabı."))

    result = assistant.answer_query(db_session, operator_user, "x")

    assert result["answer"] == "Groq cevabı."
    assert len(seen) == 1


@pytest.mark.parametrize("reply", BAD_GEMINI_REPLIES)
def test_bad_gemini_reply_alone_is_unavailable(db_session, operator_user, monkeypatch, reply):
    use_gemini(monkeypatch, FakeGemini(reply()))

    with pytest.raises(AssistantUnavailable):
        assistant.answer_query(db_session, operator_user, "x")


def test_unexpected_error_logs_only_type(db_session, operator_user, monkeypatch, caplog):
    use_gemini(monkeypatch, FakeGemini(BrokenReply()))

    with caplog.at_level(logging.INFO), pytest.raises(AssistantUnavailable) as info:
        assistant.answer_query(db_session, operator_user, "x")

    assert "ValueError" in caplog.text
    assert SECRET_DETAIL not in caplog.text
    assert SECRET_DETAIL not in str(info.value)


@pytest.mark.parametrize("body", BAD_GROQ_BODIES)
def test_unexpected_groq_json_falls_back_to_next(db_session, operator_user, monkeypatch, body):
    use_groq_key(monkeypatch)
    monkeypatch.setattr(settings, "gemini_fallback_models", "yedek-gemini")
    fake = use_gemini(monkeypatch, FakeGemini(api_error(503), text_reply("Yedek Gemini.")))
    seen = use_groq(monkeypatch, lambda n, body_=body: httpx.Response(200, json=body_))

    result = assistant.answer_query(db_session, operator_user, "x")

    assert result["answer"] == "Yedek Gemini."
    assert len(seen) == 1
    assert [c.model for c in fake.calls] == ["ana-model", "yedek-gemini"]


@pytest.mark.parametrize("body", BAD_GROQ_BODIES)
def test_unexpected_groq_json_alone_is_unavailable(db_session, operator_user, monkeypatch, body):
    monkeypatch.setattr(settings, "gemini_api_key", "")
    use_groq_key(monkeypatch)
    use_groq(monkeypatch, lambda n, body_=body: httpx.Response(200, json=body_))

    with pytest.raises(AssistantUnavailable):
        assistant.answer_query(db_session, operator_user, "x")


def test_all_providers_broken_endpoint_503(client, monkeypatch):
    use_groq_key(monkeypatch)
    use_gemini(monkeypatch, FakeGemini(no_candidates()))
    use_groq(monkeypatch, lambda n, body: httpx.Response(200, json={"choices": []}))

    response = client.post("/api/assistant/query", json={"query": "selam"})

    assert response.status_code == 503
    assert response.json() == {"detail": "Asistan şu anda kullanılamıyor"}


def test_sdk_timeout_falls_back_to_groq(db_session, operator_user, monkeypatch):
    use_groq_key(monkeypatch)
    use_gemini(monkeypatch, FakeGemini(httpx2.ReadTimeout("yavaş")))
    seen = use_groq(monkeypatch, lambda n, body: groq_reply("Groq cevabı."))

    result = assistant.answer_query(db_session, operator_user, "x")

    assert result["answer"] == "Groq cevabı."
    assert len(seen) == 1


def test_sdk_timeout_alone_is_timeout_error(db_session, operator_user, monkeypatch):
    use_gemini(monkeypatch, FakeGemini(httpx2.ReadTimeout("yavaş")))

    with pytest.raises(TimeoutError):
        assistant.answer_query(db_session, operator_user, "x")


def test_sdk_timeout_endpoint_504(client, monkeypatch):
    use_gemini(monkeypatch, FakeGemini(httpx2.ConnectTimeout("yavaş")))

    response = client.post("/api/assistant/query", json={"query": "selam"})

    assert response.status_code == 504


def test_sdk_connection_error_is_unavailable(db_session, operator_user, monkeypatch):
    use_gemini(monkeypatch, FakeGemini(httpx2.ConnectError("yok")))

    with pytest.raises(AssistantUnavailable):
        assistant.answer_query(db_session, operator_user, "x")


# ---------- kalan süre ve sağlayıcı modülleri ----------


def test_no_attempt_starts_with_little_time_left(db_session, operator_user, monkeypatch):
    fake = use_gemini(monkeypatch, FakeGemini(text_reply("Geç kalındı.")))
    monkeypatch.setattr(llm, "new_deadline", lambda: llm.Deadline(llm.MIN_REQUEST_SECONDS - 1))

    with pytest.raises(TimeoutError):
        assistant.answer_query(db_session, operator_user, "x")

    assert fake.calls == []


def test_next_provider_skipped_when_time_runs_low(db_session, operator_user, monkeypatch):
    use_groq_key(monkeypatch)
    deadline = llm.Deadline(20)
    monkeypatch.setattr(llm, "new_deadline", lambda: deadline)

    class SlowFailingGemini(FakeGemini):
        def generate_content(self, *, model, contents, config):
            deadline.end = time.monotonic() + llm.MIN_REQUEST_SECONDS - 1
            return super().generate_content(model=model, contents=contents, config=config)

    use_gemini(monkeypatch, SlowFailingGemini(api_error(503)))
    seen = use_groq(monkeypatch, lambda n, body: groq_reply("Geç kalındı."))

    with pytest.raises(TimeoutError):
        assistant.answer_query(db_session, operator_user, "x")

    assert seen == []


def test_no_provider_check_comes_before_imports(db_session, monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "")
    imported = []
    monkeypatch.setattr(llm, "import_module", imported.append)

    with pytest.raises(llm.LLMError, match="yapılandırılmamış"):
        llm.ask(db_session, "sistem", "x", llm.Deadline(20))

    assert imported == []


def test_missing_provider_module_is_unavailable(db_session, operator_user, monkeypatch):
    monkeypatch.setitem(sys.modules, "app.agents.gemini", None)

    with pytest.raises(AssistantUnavailable):
        assistant.answer_query(db_session, operator_user, "x")


def test_missing_provider_module_falls_back_to_groq(db_session, operator_user, monkeypatch):
    use_groq_key(monkeypatch)
    monkeypatch.setitem(sys.modules, "app.agents.gemini", None)
    use_groq(monkeypatch, lambda n, body: groq_reply("Groq cevabı."))

    assert assistant.answer_query(db_session, operator_user, "x")["answer"] == "Groq cevabı."


def test_missing_provider_module_endpoint_503(client, monkeypatch):
    monkeypatch.setitem(sys.modules, "app.agents.gemini", None)

    response = client.post("/api/assistant/query", json={"query": "selam"})

    assert response.status_code == 503


# ---------- analyze_event ----------


def test_analysis_has_three_steps_in_order(db_session, event, monkeypatch):
    fake = use_gemini(
        monkeypatch, FakeGemini(text_reply("KKD yükümlülüğü ilgili."), text_reply("İnceleyin."))
    )

    result = assistant.analyze_event(db_session, event)

    assert [s["agent"] for s in result["steps"]] == ["watcher", "regulation", "coordinator"]
    assert [s["text"] for s in result["steps"][1:]] == ["KKD yükümlülüğü ilgili.", "İnceleyin."]
    assert all(isinstance(s["at"], datetime) and s["at"].tzinfo for s in result["steps"])
    assert isinstance(result["total_ms"], int) and result["total_ms"] >= 0
    # araç tanımı gönderilmez (analiz araçsız)
    assert all(c.config.tools is None for c in fake.calls)


def test_watcher_text_comes_from_event_data(db_session, event, monkeypatch):
    use_gemini(monkeypatch, FakeGemini(text_reply("a"), text_reply("b")))

    watcher = assistant.analyze_event(db_session, event)["steps"][0]["text"]

    assert f"OLY-{event.id:03d}" in watcher
    assert "Kimyasal Depo" in watcher and "baret eksikliği" in watcher
    assert "%91" in watcher and "yüksek" in watcher
    assert "12:00" in watcher  # 09:00 UTC = 12:00 İstanbul


def test_coordinator_receives_previous_steps(db_session, event, monkeypatch):
    fake = use_gemini(
        monkeypatch, FakeGemini(text_reply("Mevzuat yorumu."), text_reply("Karar."))
    )

    assistant.analyze_event(db_session, event)

    regulation_query = fake.calls[0].contents[0].parts[0].text
    coordinator_query = fake.calls[1].contents[0].parts[0].text
    assert "baret eksikliği" in regulation_query
    assert "Mevzuat yorumu." in coordinator_query
    assert "Kimyasal Depo" in coordinator_query


def test_regulation_texts_go_into_regulation_prompt(db_session, event, monkeypatch):
    monkeypatch.setattr(regulation, "load", lambda event_type: "MADDE-TEST: baret zorunlu")
    fake = use_gemini(monkeypatch, FakeGemini(text_reply("a"), text_reply("b")))

    assistant.analyze_event(db_session, event)

    assert "MADDE-TEST: baret zorunlu" in fake.calls[0].contents[0].parts[0].text


def test_missing_regulation_text_is_stated(db_session, event, monkeypatch):
    monkeypatch.setattr(regulation, "load", lambda event_type: "")
    fake = use_gemini(monkeypatch, FakeGemini(text_reply("a"), text_reply("b")))

    assistant.analyze_event(db_session, event)

    assert "mevzuat metni tanımlı değil" in fake.calls[0].contents[0].parts[0].text


def test_analysis_without_keys_is_unavailable(db_session, event, monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "")

    with pytest.raises(AssistantUnavailable):
        assistant.analyze_event(db_session, event)


def test_analysis_empty_model_text_is_unavailable(db_session, event, monkeypatch):
    use_gemini(monkeypatch, FakeGemini(text_reply("  "), text_reply("b")))

    with pytest.raises(AssistantUnavailable):
        assistant.analyze_event(db_session, event)


def test_analysis_timeout_propagates(db_session, event, monkeypatch):
    use_gemini(monkeypatch, FakeGemini(api_error(504)))

    with pytest.raises(TimeoutError):
        assistant.analyze_event(db_session, event)


# ---------- mevzuat yükleyici ----------


def test_regulation_loader_reads_files_for_event_type(tmp_path, monkeypatch):
    (tmp_path / "genel.md").write_text("GENEL METİN", encoding="utf-8")
    (tmp_path / "kkd.md").write_text("KKD METNİ", encoding="utf-8")
    monkeypatch.setattr(regulation, "REGULATIONS_DIR", tmp_path)
    regulation.load.cache_clear()

    text = regulation.load("no_helmet")

    assert "GENEL METİN" in text and "KKD METNİ" in text
    assert regulation.load("bilinmeyen_tur") == ""
    regulation.load.cache_clear()


def test_regulation_loader_skips_missing_files_and_caps_length(tmp_path, monkeypatch):
    (tmp_path / "genel.md").write_text("x" * (regulation.MAX_CHARS + 500), encoding="utf-8")
    monkeypatch.setattr(regulation, "REGULATIONS_DIR", tmp_path)
    regulation.load.cache_clear()

    assert len(regulation.load("no_vest")) == regulation.MAX_CHARS
    regulation.load.cache_clear()


# ---------- uçtan uca (Berkay'ın uçları + gerçek fonksiyonlar, sahte model) ----------


def test_query_endpoint_end_to_end(client, event, monkeypatch):
    use_gemini(
        monkeypatch,
        FakeGemini(
            call_reply("acknowledge_alarm", {"event_id": event.id}),
            text_reply("İnceleme önerisi hazırladım."),
        ),
    )

    response = client.post("/api/assistant/query", json={"query": "OLY-001'i incele"})

    assert response.status_code == 200
    assert response.json() == {
        "answer": "İnceleme önerisi hazırladım.",
        "actions": [{"type": "acknowledge_alarm", "event_id": event.id}],
    }


def test_analysis_endpoint_end_to_end(client, event, monkeypatch):
    use_gemini(monkeypatch, FakeGemini(text_reply("Mevzuat yorumu."), text_reply("Karar özeti.")))

    first = client.get(f"/api/events/{event.id}/analysis")
    second = client.get(f"/api/events/{event.id}/analysis")  # kayıttan gelir, model çağrılmaz

    assert first.status_code == 200
    body = first.json()
    assert body["event_id"] == event.id
    assert [s["agent"] for s in body["steps"]] == ["watcher", "regulation", "coordinator"]
    assert body["steps"][2]["text"] == "Karar özeti."
    assert second.json() == body


def test_endpoints_return_503_when_all_providers_fail(client, event, monkeypatch):
    use_gemini(monkeypatch, FakeGemini(api_error(503)))

    response = client.post("/api/assistant/query", json={"query": "x"})

    assert response.status_code == 503
    assert "gizli" not in response.text


def test_endpoints_return_504_on_timeout(client, event, monkeypatch):
    use_gemini(monkeypatch, FakeGemini(api_error(504)))

    assert client.get(f"/api/events/{event.id}/analysis").status_code == 504


# ---------- hata veren modelin atlanması ----------


def test_failed_model_is_skipped_on_next_request(db_session, operator_user, monkeypatch):
    monkeypatch.setattr(settings, "groq_api_key", "test-groq")
    fake = use_gemini(monkeypatch, FakeGemini(api_error(504)))
    use_groq(monkeypatch, lambda n, body: groq_reply("Groq."))

    assistant.answer_query(db_session, operator_user, "bir")
    assistant.answer_query(db_session, operator_user, "iki")

    assert len(fake.calls) == 1  # ikinci istekte Gemini hiç denenmedi


def test_analysis_does_not_retry_failed_gemini_for_second_step(db_session, event, monkeypatch):
    monkeypatch.setattr(settings, "groq_api_key", "test-groq")
    fake = use_gemini(monkeypatch, FakeGemini(api_error(504)))
    seen = use_groq(monkeypatch, lambda n, body: groq_reply(f"Groq adım {n}."))

    result = assistant.analyze_event(db_session, event)

    assert [s["text"] for s in result["steps"][1:]] == ["Groq adım 1.", "Groq adım 2."]
    assert len(fake.calls) == 1 and len(seen) == 2


def test_cooldown_ends_and_success_clears_it(db_session, operator_user, monkeypatch):
    monkeypatch.setattr(settings, "groq_api_key", "test-groq")
    fake = use_gemini(
        monkeypatch, FakeGemini(api_error(503), text_reply("Gemini döndü."))
    )
    use_groq(monkeypatch, lambda n, body: groq_reply("Groq."))

    assistant.answer_query(db_session, operator_user, "bir")
    llm._cooldown.clear()  # bekleme süresi dolmuş gibi
    result = assistant.answer_query(db_session, operator_user, "iki")

    assert result["answer"] == "Gemini döndü."
    assert len(fake.calls) == 2
    assert ("gemini", "ana-model") not in llm._cooldown


def test_all_models_cooling_still_tries_them(db_session, operator_user, monkeypatch):
    fake = use_gemini(monkeypatch, FakeGemini(api_error(503), text_reply("Tekrar denendi.")))

    with pytest.raises(AssistantUnavailable):
        assistant.answer_query(db_session, operator_user, "bir")
    result = assistant.answer_query(db_session, operator_user, "iki")

    assert result["answer"] == "Tekrar denendi."
    assert len(fake.calls) == 2


def test_cooldown_can_be_disabled(db_session, operator_user, monkeypatch):
    monkeypatch.setattr(settings, "assistant_provider_cooldown_seconds", 0)
    monkeypatch.setattr(settings, "groq_api_key", "test-groq")
    fake = use_gemini(monkeypatch, FakeGemini(api_error(504), api_error(504)))
    use_groq(monkeypatch, lambda n, body: groq_reply("Groq."))

    assistant.answer_query(db_session, operator_user, "bir")
    assistant.answer_query(db_session, operator_user, "iki")

    assert len(fake.calls) == 2


@pytest.mark.parametrize(
    "query",
    [
        "Baret takmamak hangi yönetmeliğe aykırı?",
        "Bu yönetmeliği özetle",
        "Yelek zorunlu mu?",
        "İSG kurallarına göre ne yapmalıyım?",
        "ISG kuralları neler",
        "isg uzmanı ne yapar",
        "6331 sayılı kanunun 4. maddesi",
        "İş sağlığı açısından ne gerekir?",
        "Koruyucu donanım kullanmayana ne olur?",
        "Bu yasaya göre ne yapmalıyım?",
    ],
)
def test_is_question_true(query):
    assert regulation.is_question(query)


@pytest.mark.parametrize(
    "query",
    [
        "Son 24 saatte kaç olay oldu?",
        "Kamera durumları ne?",
        "Kaç baret ihlali var?",
        "Yasaklı bölgede kaç olay var?",
        "Yasak bölgeye kim girdi?",
    ],
)
def test_is_question_false(query):
    assert not regulation.is_question(query)


def test_mevzuat_sorusunda_prompta_mevzuat_girer(monkeypatch):
    from app.agents import assistant, regulation

    assert regulation.is_question("Baret mevzuatı nedir?")
    assert regulation.is_question("KKD yönetmeliği ne diyor")
    assert regulation.is_question("MADDE 4 nedir")
    assert not regulation.is_question("Son 1 saatte kaç ihlal oldu?")

    seen = {}

    def fake_ask(db, system, query, deadline, tools=True):
        seen["system"] = system
        return llm.ChatResult(text="tamam", actions=[])

    monkeypatch.setattr(assistant, "_ask", fake_ask)
    assistant.answer_query(None, None, "Baret mevzuatı nedir?")
    assert "Mevzuat metni (resmî" in seen["system"] and "6331" in seen["system"]
    assistant.answer_query(None, None, "Son 1 saatte kaç ihlal oldu?")
    assert "Mevzuat metni (resmî" not in seen["system"]


def test_plain_text_markdown_isaretlerini_siler():
    assert assistant.plain_text("**Ek-2**: `kod` # değil\n## Başlık\n- madde") == (
        "Ek-2: kod # değil\nBaşlık\n- madde"
    )


def test_asistan_promptu_aktif_kamerayi_canli_saymaz():
    """`is_active` canlı yayın demek değil; "çevrimiçi" sorusunda model bunu belirtmeli."""
    from app.agents.prompts import assistant_prompt

    prompt = assistant_prompt()
    assert "is_active" in prompt
    assert "canlı yayın durumunu bilmediğini" in prompt


def test_mevzuat_promptu_ihlal_yargisini_yasaklar():
    """Bir analizde Mevzuat ajanı "önemli bir ihlal teşkil etmektedir" dedi."""
    from app.agents.prompts import REGULATION_PROMPT

    assert "ihlal teşkil eder" in REGULATION_PROMPT
    assert "yargıda bulunma" in REGULATION_PROMPT
