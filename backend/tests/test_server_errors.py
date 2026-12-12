"""Yakalanmayan hatalar: CORS başlıklı 500, metin sızmaz; diğer hata kodları ve WebSocket aynı kalır."""

import asyncio
import logging

import pytest
from starlette.websockets import WebSocketDisconnect

from app.agents import assistant
from app.core.config import settings
from app.core.errors import DETAIL, UnhandledErrorMiddleware

URL = "/api/assistant/query"
SECRET = "gizli-hata-metni"
BLOCKED_ORIGIN = "http://izinsiz.example"


@pytest.fixture
def allowed_origin() -> str:
    if "*" in settings.cors_origins or not settings.cors_origins:
        pytest.skip("CORS_ORIGINS belirli bir köken içermiyor")
    return settings.cors_origins[0]


@pytest.fixture
def crashing(monkeypatch):
    def crash(db, user, query):
        raise RuntimeError(SECRET)

    monkeypatch.setattr(assistant, "answer_query", crash)


def test_unhandled_error_500_with_cors_header(client, crashing, allowed_origin, caplog):
    with caplog.at_level(logging.ERROR, logger="app.core.errors"):
        response = client.post(URL, json={"query": "selam"}, headers={"Origin": allowed_origin})

    assert response.status_code == 500
    assert response.json() == {"detail": DETAIL}
    assert response.headers["access-control-allow-origin"] == allowed_origin
    assert SECRET not in response.text
    assert "RuntimeError" in caplog.text
    assert "test_server_errors.py" in caplog.text
    assert SECRET not in caplog.text


def test_unhandled_error_no_cors_header_for_blocked_origin(client, crashing):
    response = client.post(URL, json={"query": "selam"}, headers={"Origin": BLOCKED_ORIGIN})

    assert response.status_code == 500
    assert response.json() == {"detail": DETAIL}
    assert "access-control-allow-origin" not in response.headers


def test_404_unchanged(client, allowed_origin):
    response = client.get("/api/events/999999", headers={"Origin": allowed_origin})

    assert response.status_code == 404
    assert response.json() == {"detail": "Olay bulunamadı"}
    assert response.headers["access-control-allow-origin"] == allowed_origin


def test_422_unchanged(client):
    response = client.post(URL, json={"query": ""})

    assert response.status_code == 422
    assert isinstance(response.json()["detail"], list)


def test_401_and_503_unchanged(anon_client, client):
    assert anon_client.post(URL, json={"query": "selam"}).status_code == 401
    response = client.post(URL, json={"query": "selam"})
    assert response.status_code == 503
    assert response.json() == {"detail": "Asistan şu anda kullanılamıyor"}


def test_websocket_still_closes_with_its_own_code(anon_client):
    with anon_client.websocket_connect("/ws/alarms?token=bozuk") as ws:
        with pytest.raises(WebSocketDisconnect) as info:
            ws.receive_json()

    assert info.value.code == 1008


def test_middleware_does_not_touch_websocket_scope():
    async def failing_app(scope, receive, send):
        raise RuntimeError(SECRET)

    async def unused(*args):
        raise AssertionError("WebSocket'e yanıt yazılmamalı")

    middleware = UnhandledErrorMiddleware(failing_app)

    with pytest.raises(RuntimeError):
        asyncio.run(middleware({"type": "websocket"}, unused, unused))


def test_error_after_response_started_is_reraised():
    sent = []

    async def half_app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        raise RuntimeError(SECRET)

    async def record(message):
        sent.append(message)

    middleware = UnhandledErrorMiddleware(half_app)

    with pytest.raises(RuntimeError):
        asyncio.run(middleware({"type": "http"}, None, record))

    assert [m["status"] for m in sent] == [200]
