import importlib
import logging
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import TokenQueryFilter, mask_token_query
from app.core.security import create_access_token
from app.models import AnomalyEvent, Camera, User
from app.models.enums import EventSeverity, EventType

JPEG = b"\xff\xd8\xff\xe0" + b"\x01" * 100


@pytest.fixture
def media(monkeypatch, tmp_path) -> Path:
    root = tmp_path / "media"
    (root / "snapshots").mkdir(parents=True)
    monkeypatch.setattr(settings, "media_dir", root)
    return root


@pytest.fixture
def make_event(db_session: Session):
    camera = Camera(name="Pres Hattı", area="Üretim")
    db_session.add(camera)
    db_session.flush()

    def _make(snapshot_path: str | None) -> AnomalyEvent:
        event = AnomalyEvent(
            camera_id=camera.id,
            type=EventType.no_helmet,
            severity=EventSeverity.high,
            confidence=0.9,
            bbox=[0.1, 0.2, 0.3, 0.4],
            track_id=1,
            model_version="yolo11s-helmet-v1",
            snapshot_path=snapshot_path,
        )
        db_session.add(event)
        db_session.commit()
        return event

    return _make


def snapshot(client: TestClient, event_id: int, token: str | None):
    params = {"token": token} if token is not None else {}
    return client.get(f"/api/events/{event_id}/snapshot", params=params)


def test_returns_jpeg_with_valid_token(anon_client, operator_user: User, media, make_event):
    (media / "snapshots" / "a.jpg").write_bytes(JPEG)
    event = make_event("snapshots/a.jpg")

    response = snapshot(anon_client, event.id, create_access_token(operator_user))

    assert response.status_code == 200
    assert response.headers["content-type"] == "image/jpeg"
    assert response.content == JPEG


def test_missing_or_invalid_token_401(anon_client, admin_user, media, make_event):
    (media / "snapshots" / "a.jpg").write_bytes(JPEG)
    event = make_event("snapshots/a.jpg")
    expired = create_access_token(admin_user, expires_delta=timedelta(minutes=-1))

    assert snapshot(anon_client, event.id, None).status_code == 401
    assert snapshot(anon_client, event.id, "bozuk").status_code == 401
    assert snapshot(anon_client, event.id, expired).status_code == 401


def test_bearer_header_alone_not_enough(client, media, make_event):
    (media / "snapshots" / "a.jpg").write_bytes(JPEG)
    event = make_event("snapshots/a.jpg")
    assert snapshot(client, event.id, None).status_code == 401


def test_inactive_user_401(anon_client, make_user, media, make_event):
    (media / "snapshots" / "a.jpg").write_bytes(JPEG)
    event = make_event("snapshots/a.jpg")
    user = make_user("eski", is_active=False)
    assert snapshot(anon_client, event.id, create_access_token(user)).status_code == 401


def test_404_cases(anon_client, admin_user, media, make_event):
    token = create_access_token(admin_user)
    no_image = make_event(None)
    missing_file = make_event("snapshots/silinmis.jpg")

    assert snapshot(anon_client, 9999, token).status_code == 404
    assert snapshot(anon_client, no_image.id, token).status_code == 404
    assert snapshot(anon_client, missing_file.id, token).status_code == 404


@pytest.mark.parametrize("make_path", [
    lambda secret: "../gizli.jpg",
    lambda secret: "snapshots/../../gizli.jpg",
    lambda secret: str(secret),
])
def test_path_traversal_404(anon_client, admin_user, media, make_event, make_path):
    secret = media.parent / "gizli.jpg"
    secret.write_bytes(JPEG)
    event = make_event(make_path(secret))

    response = snapshot(anon_client, event.id, create_access_token(admin_user))

    assert response.status_code == 404


def test_mask_token_query():
    assert mask_token_query("/api/events/1/snapshot?token=eyJ.a.b") == "/api/events/1/snapshot?token=***"
    assert mask_token_query("/ws/alarms?x=1&token=abc&y=2") == "/ws/alarms?x=1&token=***&y=2"
    assert mask_token_query("/api/events?status=new") == "/api/events?status=new"


def test_access_log_filter_masks_token():
    record = logging.LogRecord(
        "uvicorn.access", logging.INFO, __file__, 1,
        '%s - "%s %s HTTP/%s" %d',
        ("127.0.0.1:5000", "GET", "/api/events/1/snapshot?token=gizli-jwt", "1.1", 200),
        None,
    )
    TokenQueryFilter().filter(record)
    message = record.getMessage()
    assert "gizli-jwt" not in message
    assert "token=***" in message


def test_filter_installed_on_uvicorn_access_logger():
    importlib.import_module("app.main")
    logger = logging.getLogger("uvicorn.access")
    assert any(isinstance(f, TokenQueryFilter) for f in logger.filters)
