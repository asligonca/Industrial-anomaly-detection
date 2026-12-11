import logging

import pytest

from app.agents import assistant
from app.core.config import settings
from app.core.logging import safe_exception_message
from app.db.session import engine

GEMINI_KEY = "AIzaSy-test-gizli-gemini-anahtari"
QUESTION = "Ahmet Yılmaz bugün kaç kez kasksız görüldü?"


@pytest.fixture
def capture(caplog):
    caplog.set_level(logging.DEBUG)
    return caplog


def ask(client, query=QUESTION):
    return client.post("/api/assistant/query", json={"query": query})


def raising(message):
    def broken(db, user, query):
        raise assistant.AssistantUnavailable(message)

    return broken


def test_failed_login_does_not_log_password(anon_client, admin_user, capture):
    response = anon_client.post(
        "/api/auth/login", data={"username": "admin", "password": "yanlis-parola-123"}
    )

    assert response.status_code == 401
    assert "yanlis-parola-123" not in capture.text


def test_assistant_error_does_not_log_gemini_key(client, monkeypatch, capture):
    monkeypatch.setattr(settings, "gemini_api_key", GEMINI_KEY)
    monkeypatch.setattr(
        assistant, "answer_query", raising(f"400 API key not valid: ?key={GEMINI_KEY}")
    )

    assert ask(client).status_code == 503
    assert GEMINI_KEY not in capture.text
    assert "AssistantUnavailable" in capture.text


def test_assistant_error_does_not_log_question(client, monkeypatch, capture):
    monkeypatch.setattr(assistant, "answer_query", raising(f"Model reddetti: {QUESTION}"))

    assert ask(client).status_code == 503
    assert QUESTION not in capture.text


def test_assistant_error_keeps_harmless_reason(client, monkeypatch, capture):
    monkeypatch.setattr(assistant, "answer_query", raising("Gemini kotası doldu"))

    assert ask(client).status_code == 503
    assert "Gemini kotası doldu" in capture.text


def test_malformed_assistant_answer_not_logged(client, monkeypatch, capture):
    monkeypatch.setattr(
        assistant,
        "answer_query",
        lambda db, user, query: {"answer": "Gizli model yanıtı", "actions": "bozuk"},
    )

    assert ask(client).status_code == 503
    assert "Gizli model yanıtı" not in capture.text
    assert QUESTION not in capture.text


def test_safe_exception_message_hides_configured_secret(monkeypatch):
    monkeypatch.setattr(settings, "internal_api_key", "internal-gizli-anahtar")

    message = safe_exception_message(ValueError("X-API-Key=internal-gizli-anahtar reddedildi"))

    assert message == "ValueError (mesaj gizli bilgi içerdiği için yazılmadı)"


def test_safe_exception_message_ignores_empty_values():
    assert safe_exception_message(ValueError("bağlantı koptu"), "") == "bağlantı koptu"


def test_app_engine_hides_sql_parameters():
    """Yakalanmayan DB hatasının metninde `stream_url` parolası ya da soru metni görünmesin."""
    assert engine.hide_parameters is True
