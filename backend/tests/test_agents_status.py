from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app.core.config import settings
from app.models import AnomalyEvent, Camera, EventAnalysis, Zone
from app.models.enums import EventSeverity, EventType, ZoneRuleType
from app.services import agent_status
from app.services.events import FACILITY_TZ

URL = "/api/agents/status"
HEALTH = {
    "cameras": [
        {"camera_id": 1, "online": True, "fps": 30.0, "frames_processed": 9, "events_sent": 0},
        {"camera_id": 2, "online": True, "fps": 25.5, "frames_processed": 9, "events_sent": 0},
        {"camera_id": 3, "online": False, "fps": 0.0, "frames_processed": 0, "events_sent": 0},
    ]
}


@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch):
    """Geliştiricinin `.env`'i testleri etkilemesin: anahtar ve dedektör adresi boş."""
    monkeypatch.setattr(settings, "gemini_api_key", "")
    monkeypatch.setattr(settings, "gemini_model", "gemini-test")
    monkeypatch.setattr(settings, "groq_api_key", "")
    monkeypatch.setattr(settings, "groq_model", "groq-test")
    monkeypatch.setattr(settings, "openai_api_key", "")
    monkeypatch.setattr(settings, "openai_model", "openai-test")
    monkeypatch.setattr(settings, "detector_stream_url", "")
    monkeypatch.setattr(settings, "detector_stream_key", "")


def fake_detector(monkeypatch, handler) -> list[httpx.Request]:
    requests: list[httpx.Request] = []

    def record(request):
        requests.append(request)
        return handler(request)

    monkeypatch.setattr(settings, "detector_stream_url", "http://dedektor:8001/")
    monkeypatch.setattr(settings, "detector_stream_key", "akis-anahtari")
    monkeypatch.setattr(
        agent_status,
        "health_client",
        lambda timeout=None: httpx.Client(transport=httpx.MockTransport(record)),
    )
    return requests


def agents(response) -> dict:
    return {agent["name"]: agent for agent in response.json()["agents"]}


def make_event(db, camera, created_at, model_version="yolo11s-helmet-v1") -> AnomalyEvent:
    event = AnomalyEvent(
        camera_id=camera.id,
        type=EventType.no_helmet,
        severity=EventSeverity.high,
        confidence=0.9,
        bbox=[0.1, 0.2, 0.3, 0.4],
        model_version=model_version,
        created_at=created_at,
    )
    db.add(event)
    db.flush()
    return event


def test_requires_login_401(anon_client):
    assert anon_client.get(URL).status_code == 401


def test_empty_system_without_key_or_detector(operator_client):
    response = operator_client.get(URL)

    assert response.status_code == 200
    assert response.json() == {
        "agents": [
            {
                "name": "watcher",
                "state": "down",
                "model": None,
                "stats": {"streams": None, "fps": None, "ms_per_frame": None},
            },
            {
                "name": "regulation",
                "state": "down",
                "model": None,
                "stats": {"rules": None, "zones": 0},
            },
            {
                "name": "coordinator",
                "state": "down",
                "model": None,
                "stats": {"decisions_today": 0},
            },
        ],
        "last_decision": None,
    }


def test_gemini_key_brings_llm_agents_up(client, monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "test-anahtari")

    response = client.get(URL)

    found = agents(response)
    assert found["regulation"]["state"] == "idle"
    assert found["coordinator"]["state"] == "idle"
    assert found["coordinator"]["model"] == "gemini-test"
    assert found["watcher"]["state"] == "down"
    assert "test-anahtari" not in response.text


def test_groq_key_alone_brings_llm_agents_up(client, monkeypatch):
    monkeypatch.setattr(settings, "groq_api_key", "groq-anahtari")

    response = client.get(URL)

    found = agents(response)
    assert found["regulation"]["state"] == "idle"
    assert found["coordinator"]["state"] == "idle"
    assert found["coordinator"]["model"] == "groq/groq-test"
    assert found["regulation"]["model"] is None
    assert "groq-anahtari" not in response.text


def test_coordinator_model_shows_groq_as_fallback(client, monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "test-anahtari")
    monkeypatch.setattr(settings, "groq_api_key", "groq-anahtari")

    response = client.get(URL)

    found = agents(response)
    assert found["coordinator"]["state"] == "idle"
    assert found["coordinator"]["model"] == "gemini-test (yedek: groq/groq-test)"
    assert "test-anahtari" not in response.text and "groq-anahtari" not in response.text


def test_coordinator_model_follows_provider_order(client, monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "test-anahtari")
    monkeypatch.setattr(settings, "openai_api_key", "openai-anahtari")
    monkeypatch.setattr(settings, "llm_provider_order", "openai,gemini")

    response = client.get(URL)

    found = agents(response)
    assert found["coordinator"]["state"] == "idle"
    assert found["coordinator"]["model"] == "openai/openai-test (yedek: gemini-test)"
    assert "openai-anahtari" not in response.text


def test_watcher_reads_detector_health(client, monkeypatch):
    requests = fake_detector(monkeypatch, lambda request: httpx.Response(200, json=HEALTH))

    watcher = agents(client.get(URL))["watcher"]

    assert watcher["state"] == "idle"
    assert watcher["stats"] == {"streams": 2, "fps": 27.8, "ms_per_frame": None}
    [request] = requests
    assert str(request.url) == "http://dedektor:8001/health"
    assert request.headers["X-API-Key"] == "akis-anahtari"


def test_watcher_down_when_no_camera_online(client, monkeypatch):
    offline = {"cameras": [HEALTH["cameras"][2]]}
    fake_detector(monkeypatch, lambda request: httpx.Response(200, json=offline))

    watcher = agents(client.get(URL))["watcher"]

    assert watcher["state"] == "down"
    assert watcher["stats"] == {"streams": 0, "fps": None, "ms_per_frame": None}


def _unreachable(request):
    raise httpx.ConnectError("bağlantı reddedildi")


@pytest.mark.parametrize(
    "handler",
    [
        _unreachable,
        lambda request: httpx.Response(401, json={"detail": "API anahtarı geçersiz"}),
        lambda request: httpx.Response(200, text="<html>"),
        lambda request: httpx.Response(200, json={"status": "ok"}),
    ],
)
def test_watcher_unknown_when_health_unusable(client, monkeypatch, handler):
    fake_detector(monkeypatch, handler)

    response = client.get(URL)

    assert response.status_code == 200
    watcher = agents(response)["watcher"]
    assert watcher["state"] == "down"
    assert watcher["stats"] == {"streams": None, "fps": None, "ms_per_frame": None}


def test_counts_and_last_decision_from_database(client, db_session):
    camera = Camera(name="Pres Hattı", area="Üretim", stream_url=None)
    db_session.add(camera)
    db_session.flush()
    for active in (True, True, False):
        db_session.add(
            Zone(
                camera_id=camera.id,
                name="KKD",
                rule_type=ZoneRuleType.ppe_helmet,
                polygon=[[0.1, 0.1], [0.5, 0.1], [0.5, 0.5]],
                is_active=active,
            )
        )
    now = datetime.now(UTC)
    midnight = (
        now.astimezone(FACILITY_TZ)
        .replace(hour=0, minute=0, second=0, microsecond=0)
        .astimezone(UTC)
    )
    old = make_event(db_session, camera, now - timedelta(days=3), "eski-model")
    first = make_event(db_session, camera, now - timedelta(days=2), "yeni-model")
    make_event(db_session, camera, now - timedelta(days=4), "daha-eski-model")
    db_session.add_all(
        [
            EventAnalysis(
                event_id=old.id, steps=[], total_ms=900, created_at=midnight - timedelta(minutes=1)
            ),
            EventAnalysis(event_id=first.id, steps=[], total_ms=1500, created_at=midnight),
        ]
    )
    db_session.commit()
    first_id = first.id

    response = client.get(URL)

    found = agents(response)
    assert found["watcher"]["model"] == "yeni-model"
    assert found["regulation"]["stats"] == {"rules": None, "zones": 2}
    assert found["coordinator"]["stats"] == {"decisions_today": 1}
    assert response.json()["last_decision"] == {
        "event_id": first_id,
        "at": midnight.isoformat().replace("+00:00", "Z"),
        "total_ms": 1500,
    }
