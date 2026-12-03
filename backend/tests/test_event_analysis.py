import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.agents import assistant
from app.core.config import settings
from app.core.security import create_access_token, hash_password
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models import AnomalyEvent, Camera, EventAnalysis, User
from app.models.enums import EventSeverity, EventType, UserRole


def add_event(db: Session) -> AnomalyEvent:
    camera = Camera(name="Pres Hattı", area="Üretim", stream_url=None)
    db.add(camera)
    db.flush()
    event = AnomalyEvent(
        camera_id=camera.id,
        type=EventType.no_helmet,
        severity=EventSeverity.high,
        confidence=0.9,
        bbox=[0.1, 0.2, 0.3, 0.4],
        model_version="yolo11s-helmet-v1",
        created_at=datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
    )
    db.add(event)
    db.commit()
    return event


def result(text: str = "Baret yok") -> dict:
    return {
        "steps": [
            {"agent": "watcher", "at": datetime(2026, 12, 1, 9, 0, 1), "text": text},
            {"agent": "regulation", "at": "2026-12-01T12:00:02+03:00", "text": "KKD ihlali"},
            {"agent": "coordinator", "at": "2026-12-01T09:00:03Z", "text": "Bildirin"},
        ],
        "total_ms": 1200,
    }


@pytest.fixture
def event(db_session) -> AnomalyEvent:
    return add_event(db_session)


@pytest.fixture
def calls(monkeypatch) -> list[str]:
    """Yer tutucunun yerine sahte analiz koyar; her çağrıda olayın kamera adını kaydeder."""
    seen: list[str] = []

    def fake(db, event):
        seen.append(event.camera.name)
        return result()

    monkeypatch.setattr(assistant, "analyze_event", fake)
    return seen


def url(event_id: int) -> str:
    return f"/api/events/{event_id}/analysis"


def records(db: Session):
    return db.scalars(select(EventAnalysis)).all()


def test_requires_login_401(anon_client, event, calls):
    assert anon_client.get(url(event.id)).status_code == 401
    assert calls == []


def test_unknown_event_404(client, calls):
    assert client.get(url(999)).status_code == 404
    assert calls == []


def test_placeholder_returns_503_and_saves_nothing(client, event, db_session):
    assert client.get(url(event.id)).status_code == 503
    assert records(db_session) == []


def test_first_request_analyzes_and_saves(operator_client, event, calls, db_session):
    event_id = event.id

    response = operator_client.get(url(event_id))

    assert response.status_code == 200
    body = response.json()
    assert body["event_id"] == event_id
    assert body["total_ms"] == 1200
    assert [step["agent"] for step in body["steps"]] == ["watcher", "regulation", "coordinator"]
    assert [step["at"] for step in body["steps"]] == [
        "2026-12-01T09:00:01Z",
        "2026-12-01T09:00:02Z",
        "2026-12-01T09:00:03Z",
    ]
    assert calls == ["Pres Hattı"]
    [record] = records(db_session)
    assert record.event_id == event_id


def test_second_request_served_from_cache(client, event, calls, monkeypatch):
    first = client.get(url(event.id))

    def unavailable(db, event):
        raise assistant.AssistantUnavailable

    monkeypatch.setattr(assistant, "analyze_event", unavailable)
    second = client.get(url(event.id))

    assert second.status_code == 200
    assert second.json() == first.json()
    assert len(calls) == 1


@pytest.mark.parametrize(
    "bad",
    [
        None,
        {"steps": [], "total_ms": 1},
        {"steps": [{"agent": "other", "at": "2026-12-01T09:00:00Z", "text": "x"}], "total_ms": 1},
        {**result(), "total_ms": -1},
    ],
)
def test_malformed_result_503_and_not_cached(client, event, db_session, monkeypatch, bad):
    monkeypatch.setattr(assistant, "analyze_event", lambda db, event: bad)

    assert client.get(url(event.id)).status_code == 503
    assert records(db_session) == []


def test_slow_analysis_504_and_not_cached(client, event, db_session, monkeypatch):
    release, finished = threading.Event(), threading.Event()

    def slow(db, event):
        try:
            release.wait(5)
            return result()
        finally:
            finished.set()

    monkeypatch.setattr(assistant, "analyze_event", slow)
    monkeypatch.setattr(settings, "assistant_timeout_seconds", 0.1)
    try:
        assert client.get(url(event.id)).status_code == 504
        assert records(db_session) == []
    finally:
        release.set()
        assert finished.wait(5)


@pytest.fixture
def file_db(tmp_path):
    """Her isteğin ayrı bağlantı kullandığı dosya SQLite'ı (gerçek unique çakışması için)."""
    engine = create_engine(
        f"sqlite:///{tmp_path / 'analiz.db'}", connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)

    def override():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db] = override
    try:
        yield factory
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_concurrent_requests_keep_one_record(file_db, monkeypatch):
    with file_db() as db:
        user = User(
            username="operator",
            password_hash=hash_password("parola123"),
            role=UserRole.operator,
        )
        db.add(user)
        event_id = add_event(db).id
        headers = {"Authorization": f"Bearer {create_access_token(user)}"}
    both_inside = threading.Barrier(2, timeout=5)

    def racing(db, event):
        both_inside.wait()
        return result(f"çağrı {threading.get_ident()}")

    monkeypatch.setattr(assistant, "analyze_event", racing)

    with TestClient(app) as http, ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.map(lambda _: http.get(url(event_id), headers=headers), range(2))

    assert (first.status_code, second.status_code) == (200, 200)
    assert first.json() == second.json()
    with file_db() as db:
        assert len(records(db)) == 1
