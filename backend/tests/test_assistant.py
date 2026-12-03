import threading

import pytest
from sqlalchemy import select

from app.agents import assistant
from app.agents.tools import run_tool
from app.core.config import settings
from app.models import AgentLog
from app.services.rate_limit import assistant_limiter

URL = "/api/assistant/query"


def fake_answer(db, user, query):
    return {"answer": f"{user.username}: {query}", "actions": []}


@pytest.fixture
def working(monkeypatch):
    """Yer tutucunun yerine sorguyu geri söyleyen sahte asistan."""
    monkeypatch.setattr(assistant, "answer_query", fake_answer)


def logs(db_session):
    return db_session.scalars(select(AgentLog).order_by(AgentLog.id)).all()


def ask(client, query="Son bir saatte kaç ihlal oldu?"):
    return client.post(URL, json={"query": query})


def test_requires_login_401(anon_client, working, db_session):
    assert ask(anon_client).status_code == 401
    assert logs(db_session) == []


def test_placeholder_returns_503(client, db_session):
    response = ask(client)

    assert response.status_code == 503
    assert logs(db_session) == []


def test_unavailable_detail_does_not_leak_reason(client, monkeypatch):
    def broken(db, user, query):
        raise assistant.AssistantUnavailable("anahtar=cok-gizli")

    monkeypatch.setattr(assistant, "answer_query", broken)

    response = ask(client)

    assert response.status_code == 503
    assert "cok-gizli" not in response.text


def test_operator_gets_answer_and_log(operator_client, operator_user, working, db_session):
    response = ask(operator_client, "  Hangi kameralar çevrimiçi?  ")

    assert response.status_code == 200
    assert response.json() == {"answer": "operator: Hangi kameralar çevrimiçi?", "actions": []}
    [entry] = logs(db_session)
    assert entry.user_id == operator_user.id
    assert entry.query == "Hangi kameralar çevrimiçi?"
    assert entry.response == "operator: Hangi kameralar çevrimiçi?"
    assert entry.created_at is not None


def test_actions_returned_in_frontend_shape(client, monkeypatch):
    action = {"type": "acknowledge_alarm", "event_id": 14}
    monkeypatch.setattr(
        assistant,
        "answer_query",
        lambda db, user, query: {"answer": "İncelemeye alınsın mı?", "actions": [action]},
    )

    assert ask(client).json()["actions"] == [action]


def test_function_can_use_tools_with_its_session(client, camera, monkeypatch):
    def counting(db, user, query):
        status = run_tool(db, "get_camera_status")
        return {"answer": f"{status['active']} kamera aktif", "actions": []}

    monkeypatch.setattr(assistant, "answer_query", counting)

    assert ask(client).json()["answer"] == "1 kamera aktif"


@pytest.mark.parametrize(
    "result",
    [
        None,
        {"actions": []},
        {"answer": "", "actions": []},
        {"answer": "x", "actions": [{"type": "delete_event", "event_id": 1}]},
    ],
)
def test_malformed_result_503_and_not_logged(client, monkeypatch, db_session, result):
    monkeypatch.setattr(assistant, "answer_query", lambda db, user, query: result)

    assert ask(client).status_code == 503
    assert logs(db_session) == []


def test_slow_function_504(client, monkeypatch, db_session):
    release, finished = threading.Event(), threading.Event()

    def slow(db, user, query):
        try:
            release.wait(5)
            return {"answer": "geç kaldı", "actions": []}
        finally:
            finished.set()

    monkeypatch.setattr(assistant, "answer_query", slow)
    monkeypatch.setattr(settings, "assistant_timeout_seconds", 0.1)
    try:
        response = ask(client)

        assert response.status_code == 504
        assert not finished.is_set()
        assert logs(db_session) == []
    finally:
        release.set()
        assert finished.wait(5)


def test_timeout_raised_by_function_504(client, monkeypatch):
    def gemini_timeout(db, user, query):
        raise TimeoutError

    monkeypatch.setattr(assistant, "answer_query", gemini_timeout)

    assert ask(client).status_code == 504


@pytest.mark.parametrize("query", ["", "   ", "a" * 501])
def test_invalid_query_422(client, working, query):
    assert ask(client, query).status_code == 422


def test_500_characters_allowed(client, working):
    assert ask(client, "a" * 500).status_code == 200


def test_rate_limit_429_per_user(client, operator_client, working, monkeypatch, db_session):
    monkeypatch.setattr(settings, "assistant_rate_limit_per_minute", 2)

    assert [ask(client).status_code for _ in range(3)] == [200, 200, 429]
    assert ask(operator_client).status_code == 200
    assert len(logs(db_session)) == 3


def test_rate_limit_window_slides(client, working, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(assistant_limiter, "clock", lambda: now[0])
    monkeypatch.setattr(settings, "assistant_rate_limit_per_minute", 1)

    assert ask(client).status_code == 200
    now[0] += 45
    blocked = ask(client)
    assert blocked.status_code == 429
    assert blocked.headers["Retry-After"] == "15"
    now[0] += 15
    assert ask(client).status_code == 200


def test_failed_attempts_count_towards_limit(client, monkeypatch):
    monkeypatch.setattr(settings, "assistant_rate_limit_per_minute", 1)

    assert ask(client).status_code == 503
    assert ask(client).status_code == 429


def test_invalid_query_does_not_consume_limit(client, working, monkeypatch):
    monkeypatch.setattr(settings, "assistant_rate_limit_per_minute", 1)

    assert ask(client, "").status_code == 422
    assert ask(client).status_code == 200
