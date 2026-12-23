import os
import sys
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.models import AnomalyEvent, AuditLog, Camera
from app.models.enums import AuditAction, EventSeverity, EventType
from app.scripts import cleanup_snapshots as cleanup_module
from app.scripts.cleanup_snapshots import cleanup_snapshots

DAY = 86400


@pytest.fixture
def media(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "media_dir", tmp_path)
    (tmp_path / "snapshots").mkdir()
    return tmp_path


@pytest.fixture
def cam(db_session):
    camera = Camera(name="Pres", area="Üretim", stream_url="rtsp://x/1")
    db_session.add(camera)
    db_session.commit()
    return camera


def make_file(media, name: str, size: int = 10, age_days: float = 0):
    path = media / "snapshots" / name
    path.write_bytes(b"x" * size)
    if age_days:
        stamp = datetime.now(UTC).timestamp() - age_days * DAY
        os.utime(path, (stamp, stamp))
    return path


def make_event(db_session, cam, snapshot_path, age_days: float):
    event = AnomalyEvent(
        camera_id=cam.id,
        type=EventType.no_helmet,
        severity=EventSeverity.high,
        confidence=0.9,
        bbox=[0.1, 0.1, 0.2, 0.2],
        snapshot_path=snapshot_path,
        model_version="v1",
        created_at=datetime.now(UTC) - timedelta(days=age_days),
    )
    db_session.add(event)
    db_session.commit()
    return event


def test_old_event_snapshot_removed_and_event_kept(db_session, cam, media):
    path = make_file(media, "old.jpg", 100)
    event = make_event(db_session, cam, "snapshots/old.jpg", age_days=40)

    result = cleanup_snapshots(db_session, 30)

    assert (result.count, result.bytes) == (1, 100)
    assert not path.exists()
    db_session.refresh(event)
    assert event.snapshot_path is None
    assert db_session.get(AnomalyEvent, event.id) is not None


def test_recent_event_snapshot_kept(db_session, cam, media):
    path = make_file(media, "new.jpg")
    event = make_event(db_session, cam, "snapshots/new.jpg", age_days=5)

    result = cleanup_snapshots(db_session, 30)

    assert result.count == 0
    assert path.exists()
    db_session.refresh(event)
    assert event.snapshot_path == "snapshots/new.jpg"


def test_dry_run_deletes_nothing(db_session, cam, media):
    old = make_file(media, "old.jpg", 100)
    orphan = make_file(media, "orphan.jpg", 50, age_days=3)
    event = make_event(db_session, cam, "snapshots/old.jpg", age_days=40)

    result = cleanup_snapshots(db_session, 30, dry_run=True)

    assert (result.count, result.bytes) == (2, 150)
    assert old.exists() and orphan.exists()
    db_session.refresh(event)
    assert event.snapshot_path == "snapshots/old.jpg"


def test_old_orphan_removed_recent_orphan_kept(db_session, media):
    old = make_file(media, "old-orphan.jpg", 20, age_days=2)
    fresh = make_file(media, "fresh-orphan.jpg", 20)

    result = cleanup_snapshots(db_session, 30)

    assert (result.count, result.bytes, result.orphans) == (1, 20, 1)
    assert not old.exists()
    assert fresh.exists()


def test_missing_file_still_nulls_path(db_session, cam, media):
    event = make_event(db_session, cam, "snapshots/gone.jpg", age_days=40)

    result = cleanup_snapshots(db_session, 30)

    assert result.count == 0
    db_session.refresh(event)
    assert event.snapshot_path is None


def test_path_outside_media_dir_is_skipped(db_session, cam, media, tmp_path_factory):
    outside = tmp_path_factory.mktemp("disari") / "secret.jpg"
    outside.write_bytes(b"x" * 10)
    event = make_event(db_session, cam, str(outside), age_days=40)
    traversal = make_event(db_session, cam, "../../secret.jpg", age_days=40)

    result = cleanup_snapshots(db_session, 30)

    assert result.count == 0
    assert outside.exists()
    db_session.refresh(event)
    db_session.refresh(traversal)
    assert event.snapshot_path == str(outside)
    assert traversal.snapshot_path == "../../secret.jpg"


def test_days_zero_is_disabled(db_session, cam, media):
    path = make_file(media, "old.jpg")
    event = make_event(db_session, cam, "snapshots/old.jpg", age_days=400)

    result = cleanup_snapshots(db_session, 0)

    assert result.count == 0
    assert path.exists()
    db_session.refresh(event)
    assert event.snapshot_path == "snapshots/old.jpg"


@pytest.mark.parametrize(
    "stored",
    [
        "snapshots/linked.jpg",
        pytest.param(
            "snapshots\\linked.jpg",
            marks=pytest.mark.skipif(
                sys.platform != "win32", reason="Ters eğik çizgi yalnızca Windows'ta ayraçtır"
            ),
        ),
    ],
)
def test_linked_file_not_mistaken_for_orphan(db_session, cam, media, stored):
    path = make_file(media, "linked.jpg", age_days=5)
    make_event(db_session, cam, stored, age_days=1)

    result = cleanup_snapshots(db_session, 30)

    assert result.count == 0
    assert path.exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Ters eğik çizgi yalnızca Windows'ta ayraçtır")
def test_backslash_path_matches_forward_slash_file(db_session, cam, media):
    path = make_file(media, "win.jpg", 30)
    event = make_event(db_session, cam, "snapshots\\win.jpg", age_days=40)

    result = cleanup_snapshots(db_session, 30)

    assert (result.count, result.bytes, result.orphans) == (1, 30, 0)
    assert not path.exists()
    db_session.refresh(event)
    assert event.snapshot_path is None


def test_main_writes_audit_log(db_session, cam, media, monkeypatch, capsys):
    make_file(media, "old.jpg", 100)
    make_event(db_session, cam, "snapshots/old.jpg", age_days=40)
    monkeypatch.setattr(cleanup_module, "SessionLocal", lambda: db_session)
    monkeypatch.setattr(db_session, "close", lambda: None)
    monkeypatch.setattr(sys, "argv", ["cleanup_snapshots", "--days", "30"])

    assert cleanup_module.main() == 0

    entry = db_session.scalars(select(AuditLog)).one()
    assert entry.action == AuditAction.snapshots_cleaned.value
    assert entry.user_id is None
    assert entry.details == {"count": 1, "bytes": 100, "days": 30}
    assert "1 dosya silindi" in capsys.readouterr().out


def test_main_dry_run_writes_no_audit_log(db_session, cam, media, monkeypatch):
    path = make_file(media, "old.jpg", 100)
    make_event(db_session, cam, "snapshots/old.jpg", age_days=40)
    monkeypatch.setattr(cleanup_module, "SessionLocal", lambda: db_session)
    monkeypatch.setattr(db_session, "close", lambda: None)
    monkeypatch.setattr(sys, "argv", ["cleanup_snapshots", "--days", "30", "--dry-run"])

    assert cleanup_module.main() == 0

    assert db_session.scalars(select(AuditLog)).all() == []
    assert path.exists()


def test_main_uses_setting_and_zero_disables(db_session, cam, media, monkeypatch, capsys):
    path = make_file(media, "old.jpg")
    make_event(db_session, cam, "snapshots/old.jpg", age_days=400)
    monkeypatch.setattr(cleanup_module, "SessionLocal", lambda: db_session)
    monkeypatch.setattr(settings, "snapshot_retention_days", 0)
    monkeypatch.setattr(sys, "argv", ["cleanup_snapshots"])

    assert cleanup_module.main() == 0

    assert path.exists()
    assert db_session.scalars(select(AuditLog)).all() == []
    assert "kapalı" in capsys.readouterr().out


def test_main_writes_no_audit_log_when_nothing_deleted(db_session, cam, media, monkeypatch):
    make_file(media, "new.jpg")
    make_event(db_session, cam, "snapshots/new.jpg", age_days=1)
    monkeypatch.setattr(cleanup_module, "SessionLocal", lambda: db_session)
    monkeypatch.setattr(db_session, "close", lambda: None)
    monkeypatch.setattr(sys, "argv", ["cleanup_snapshots", "--days", "30"])

    assert cleanup_module.main() == 0

    assert db_session.scalars(select(AuditLog)).all() == []
