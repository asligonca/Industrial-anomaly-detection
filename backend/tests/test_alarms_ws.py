import asyncio
import importlib
import logging
from datetime import timedelta

import pytest
from sqlalchemy.exc import OperationalError
from starlette.websockets import WebSocketDisconnect

from app.core.config import settings
from app.core.logging import TokenQueryFilter
from app.core.security import create_access_token
from app.schemas.event import EventRead
from app.services import ingest
from app.services.alarms import AlarmBroadcaster, alarm_broadcaster
from tests.test_internal_events import API_KEY, event_data, post_event


@pytest.fixture(autouse=True)
def alarm_settings(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "internal_api_key", API_KEY)
    monkeypatch.setattr(settings, "media_dir", tmp_path / "media")
    monkeypatch.setattr(settings, "duplicate_window_seconds", 30)


@pytest.fixture
def admin_token(admin_user) -> str:
    return create_access_token(admin_user)


def ws_url(token: str) -> str:
    return f"/ws/alarms?token={token}"


def assert_closed_with(ws, code: int) -> None:
    with pytest.raises(WebSocketDisconnect) as exc:
        ws.receive_json()
    assert exc.value.code == code


def sample_event() -> EventRead:
    return EventRead.model_validate(
        {
            "id": 1,
            "camera_id": 1,
            "camera": {"id": 1, "name": "Pres Hattı", "area": "Üretim"},
            "zone_id": None,
            "zone": None,
            "type": "no_helmet",
            "severity": "high",
            "confidence": 0.9,
            "bbox": [0.1, 0.2, 0.3, 0.4],
            "snapshot_url": None,
            "track_id": 7,
            "model_version": "yolo11s-helmet-v1",
            "status": "new",
            "created_at": "2026-12-01T10:00:00Z",
        }
    )


@pytest.mark.parametrize("query", ["", "?token=", "?token=bozuk.jwt.degeri"])
def test_missing_or_invalid_token_closes_1008(anon_client, query):
    with anon_client.websocket_connect(f"/ws/alarms{query}") as ws:
        assert_closed_with(ws, 1008)
    assert alarm_broadcaster.subscriber_count == 0


def test_expired_token_closes_1008(anon_client, admin_user):
    token = create_access_token(admin_user, timedelta(minutes=-1))
    with anon_client.websocket_connect(ws_url(token)) as ws:
        assert_closed_with(ws, 1008)


def test_inactive_user_closes_1008(anon_client, make_user):
    token = create_access_token(make_user("pasif", is_active=False))
    with anon_client.websocket_connect(ws_url(token)) as ws:
        assert_closed_with(ws, 1008)


def test_connection_closed_1008_when_token_expires(anon_client, admin_user):
    token = create_access_token(admin_user, timedelta(seconds=3))
    with anon_client.websocket_connect(ws_url(token)) as ws:
        assert alarm_broadcaster.subscriber_count == 1
        assert_closed_with(ws, 1008)
    assert alarm_broadcaster.subscriber_count == 0


def test_ingest_broadcasts_event_created(client, anon_client, camera, admin_token):
    with client.websocket_connect(ws_url(admin_token)) as ws:
        response = post_event(anon_client, event_data(camera["id"]))
        assert response.status_code == 201
        message = ws.receive_json()

    assert message == {"type": "event.created", "data": response.json()}
    assert message["data"]["code"] == f"OLY-{response.json()['id']:03d}"


def test_operator_receives_alarms(operator_client, anon_client, camera, operator_user):
    token = create_access_token(operator_user)
    with operator_client.websocket_connect(ws_url(token)) as ws:
        assert post_event(anon_client, event_data(camera["id"])).status_code == 201
        assert ws.receive_json()["type"] == "event.created"


def test_status_change_broadcasts_event_updated(client, anon_client, camera, admin_token):
    created = post_event(anon_client, event_data(camera["id"])).json()

    with client.websocket_connect(ws_url(admin_token)) as ws:
        response = client.patch(
            f"/api/events/{created['id']}/status", json={"status": "reviewing", "note": "bakılıyor"}
        )
        assert response.status_code == 200
        message = ws.receive_json()

    expected = {key: value for key, value in response.json().items() if key != "actions"}
    assert message == {"type": "event.updated", "data": expected}
    assert message["data"]["status"] == "reviewing"


def test_rejected_status_change_sends_nothing(client, anon_client, camera, admin_token):
    created = post_event(anon_client, event_data(camera["id"])).json()

    with client.websocket_connect(ws_url(admin_token)) as ws:
        rejected = client.patch(f"/api/events/{created['id']}/status", json={"status": "new"})
        assert rejected.status_code == 409
        client.patch(f"/api/events/{created['id']}/status", json={"status": "reviewing"})
        message = ws.receive_json()

    assert message["type"] == "event.updated"
    assert message["data"]["status"] == "reviewing"


def test_duplicate_and_suppressed_ingest_send_nothing(client, anon_client, camera, admin_token):
    data = event_data(camera["id"])
    first = post_event(anon_client, data).json()

    with client.websocket_connect(ws_url(admin_token)) as ws:
        repeated = post_event(anon_client, data)
        suppressed = post_event(anon_client, event_data(camera["id"]))
        assert repeated.status_code == 200
        assert suppressed.status_code == 200
        client.patch(f"/api/events/{first['id']}/status", json={"status": "reviewing"})
        message = ws.receive_json()

    assert message["type"] == "event.updated"
    assert message["data"]["id"] == first["id"]


def test_rolled_back_ingest_sends_nothing(client, anon_client, camera, admin_token, monkeypatch):
    data = event_data(camera["id"], track_id=None)
    existing = post_event(anon_client, data).json()
    real_find = ingest.find_by_event_id
    calls: list[str] = []

    def racing_find(db, event_id):
        calls.append(event_id)
        return None if len(calls) == 1 else real_find(db, event_id)

    monkeypatch.setattr(ingest, "find_by_event_id", racing_find)

    with client.websocket_connect(ws_url(admin_token)) as ws:
        response = post_event(anon_client, data)
        assert response.status_code == 200
        assert response.json()["id"] == existing["id"]
        assert len(calls) == 2
        client.patch(f"/api/events/{existing['id']}/status", json={"status": "reviewing"})
        message = ws.receive_json()

    assert message["type"] == "event.updated"


def test_failed_status_commit_sends_nothing(client, anon_client, camera, admin_token, db_session):
    created = post_event(anon_client, event_data(camera["id"])).json()
    url = f"/api/events/{created['id']}/status"

    def failing_commit():
        raise OperationalError("COMMIT", {}, Exception("disk dolu"))

    with client.websocket_connect(ws_url(admin_token)) as ws:
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(db_session, "commit", failing_commit)
            response = client.patch(url, json={"status": "confirmed"})
            assert response.status_code == 500
            assert "disk dolu" not in response.text
        db_session.rollback()
        client.patch(url, json={"status": "reviewing"})
        message = ws.receive_json()

    assert message["type"] == "event.updated"
    assert message["data"]["status"] == "reviewing"


def test_every_client_receives_message(client, anon_client, camera, admin_token, operator_user):
    with (
        client.websocket_connect(ws_url(admin_token)) as first,
        client.websocket_connect(ws_url(create_access_token(operator_user))) as second,
    ):
        assert alarm_broadcaster.subscriber_count == 2
        post_event(anon_client, event_data(camera["id"]))
        assert first.receive_json()["type"] == "event.created"
        assert second.receive_json()["type"] == "event.created"


def test_disconnected_client_removed(client, admin_token):
    with client.websocket_connect(ws_url(admin_token)):
        assert alarm_broadcaster.subscriber_count == 1
    assert alarm_broadcaster.subscriber_count == 0


def test_overflowing_client_closed_1013(client, admin_token):
    with client.websocket_connect(ws_url(admin_token)) as ws:
        [subscriber] = list(alarm_broadcaster._subscribers)
        subscriber.loop.call_soon_threadsafe(subscriber.overflowed.set)
        assert_closed_with(ws, 1013)
    assert alarm_broadcaster.subscriber_count == 0


def test_full_queue_does_not_block_other_clients():
    broadcaster = AlarmBroadcaster(queue_size=1)

    async def scenario():
        slow = broadcaster.subscribe()
        fast = broadcaster.subscribe()
        slow.queue.put_nowait({"type": "bekleyen"})
        broadcaster.publish("event.created", sample_event())
        await asyncio.sleep(0)
        return slow, fast

    slow, fast = asyncio.run(scenario())

    assert slow.overflowed.is_set()
    assert slow.queue.qsize() == 1
    assert not fast.overflowed.is_set()
    message = fast.queue.get_nowait()
    assert message["type"] == "event.created"
    assert message["data"]["created_at"] == "2026-12-01T10:00:00Z"


def test_subscriber_with_closed_loop_removed_on_publish():
    broadcaster = AlarmBroadcaster()

    async def connect():
        broadcaster.subscribe()

    asyncio.run(connect())
    assert broadcaster.subscriber_count == 1

    broadcaster.publish("event.created", sample_event())

    assert broadcaster.subscriber_count == 0


def test_websocket_log_masks_token():
    importlib.import_module("app.main")
    logger = logging.getLogger("uvicorn.error")
    assert any(isinstance(f, TokenQueryFilter) for f in logger.filters)

    record = logging.LogRecord(
        "uvicorn.error", logging.INFO, __file__, 1,
        '%s - "WebSocket %s" [accepted]',
        ("127.0.0.1:5000", "/ws/alarms?token=gizli-jwt"),
        None,
    )
    for log_filter in logger.filters:
        log_filter.filter(record)

    assert "gizli-jwt" not in record.getMessage()
    assert "token=***" in record.getMessage()
