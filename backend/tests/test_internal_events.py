import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import AnomalyEvent, AuditLog, Zone
from app.services.ingest import MAX_SNAPSHOT_BYTES

API_KEY = "test-internal-anahtari"
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 200
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 200


@pytest.fixture(autouse=True)
def internal_settings(monkeypatch, tmp_path) -> Path:
    media = tmp_path / "media"
    monkeypatch.setattr(settings, "internal_api_key", API_KEY)
    monkeypatch.setattr(settings, "media_dir", media)
    monkeypatch.setattr(settings, "duplicate_window_seconds", 30)
    return media


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def event_data(camera_id: int, **overrides) -> dict:
    data = {
        "camera_id": camera_id,
        "type": "no_helmet",
        "confidence": 0.91,
        "bbox": [0.74, 0.25, 0.84, 1.0],
        "track_id": 412,
        "model_version": "yolo11s-helmet-v1",
        "timestamp": _iso(datetime.now(UTC) - timedelta(seconds=5)),
        "zone_id": None,
        "event_id": str(uuid.uuid4()),
    }
    data.update(overrides)
    return data


def post_event(
    client: TestClient,
    data: dict | str,
    snapshot: tuple[str, bytes, str] | None = None,
    key: str | bytes | None = API_KEY,
):
    headers = {"X-API-Key": key} if key is not None else {}
    form = {"data": data if isinstance(data, str) else json.dumps(data)}
    files = {"snapshot": snapshot} if snapshot else None
    return client.post("/api/internal/events", data=form, files=files, headers=headers)


def event_count(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(AnomalyEvent))


@pytest.fixture
def second_camera(client: TestClient) -> dict:
    response = client.post(
        "/api/cameras",
        json={"name": "Depo Girişi", "area": "Depo", "stream_url": "rtsp://10.0.1.12/stream"},
    )
    assert response.status_code == 201
    return response.json()


def test_missing_or_wrong_key_401(anon_client, camera):
    assert post_event(anon_client, event_data(camera["id"]), key=None).status_code == 401
    assert post_event(anon_client, event_data(camera["id"]), key="yanlis").status_code == 401
    assert anon_client.get("/api/internal/cameras").status_code == 401


def test_non_ascii_key_401(anon_client, camera):
    response = post_event(anon_client, event_data(camera["id"]), key="şifre".encode("utf-8"))
    assert response.status_code == 401


def test_key_not_configured_503(anon_client, camera, monkeypatch):
    monkeypatch.setattr(settings, "internal_api_key", "")
    assert post_event(anon_client, event_data(camera["id"])).status_code == 503
    response = anon_client.get("/api/internal/cameras", headers={"X-API-Key": ""})
    assert response.status_code == 503


def test_creates_event_with_snapshot(anon_client, camera, db_session, internal_settings):
    data = event_data(camera["id"])
    response = post_event(anon_client, data, ("snapshot.jpg", JPEG, "image/jpeg"))

    assert response.status_code == 201
    body = response.json()
    assert body["camera"] == {"id": camera["id"], "name": "Pres Hattı", "area": "Üretim"}
    assert body["type"] == "no_helmet"
    assert body["severity"] == "high"
    assert body["status"] == "new"
    assert body["bbox"] == data["bbox"]
    assert body["track_id"] == 412
    assert body["model_version"] == "yolo11s-helmet-v1"
    assert body["created_at"] == data["timestamp"]
    assert body["snapshot_url"] == f"/api/events/{body['id']}/snapshot"
    assert "snapshot_path" not in body

    event = db_session.get(AnomalyEvent, body["id"])
    assert event.event_id == data["event_id"]
    assert event.snapshot_path.startswith("snapshots/")
    assert not Path(event.snapshot_path).is_absolute()
    assert (internal_settings / event.snapshot_path).read_bytes() == JPEG


def test_creates_audit_entry(anon_client, camera, db_session):
    body = post_event(anon_client, event_data(camera["id"])).json()
    entry = db_session.scalar(select(AuditLog).where(AuditLog.action == "event.created"))
    assert entry.user_id is None
    assert entry.target_type == "event"
    assert entry.target_id == body["id"]
    assert entry.details == {"label": body["code"]}


def test_without_snapshot_url_is_null(anon_client, camera):
    response = post_event(anon_client, event_data(camera["id"]))
    assert response.status_code == 201
    assert response.json()["snapshot_url"] is None


def test_same_event_id_returns_existing(anon_client, camera, db_session, internal_settings):
    data = event_data(camera["id"])
    first = post_event(anon_client, data, ("snapshot.jpg", JPEG, "image/jpeg"))
    second = post_event(anon_client, data, ("snapshot.jpg", JPEG, "image/jpeg"))

    assert first.status_code == 201
    assert second.status_code == 200
    assert second.json()["id"] == first.json()["id"]
    assert event_count(db_session) == 1
    assert len(list((internal_settings / "snapshots").iterdir())) == 1


def test_duplicate_suppressed_within_window(anon_client, camera, db_session):
    first = post_event(anon_client, event_data(camera["id"]))
    second = post_event(anon_client, event_data(camera["id"]))

    assert first.status_code == 201
    assert second.status_code == 200
    assert second.json()["id"] == first.json()["id"]
    assert event_count(db_session) == 1


def test_duplicate_not_suppressed_for_other_camera(anon_client, camera, second_camera, db_session):
    assert post_event(anon_client, event_data(camera["id"])).status_code == 201
    assert post_event(anon_client, event_data(second_camera["id"])).status_code == 201
    assert event_count(db_session) == 2


def test_duplicate_not_suppressed_for_other_type_or_track(anon_client, camera, db_session):
    assert post_event(anon_client, event_data(camera["id"])).status_code == 201
    assert post_event(anon_client, event_data(camera["id"], type="no_vest")).status_code == 201
    assert post_event(anon_client, event_data(camera["id"], track_id=413)).status_code == 201
    assert event_count(db_session) == 3


def test_no_suppression_without_track_id(anon_client, camera, db_session):
    assert post_event(anon_client, event_data(camera["id"], track_id=None)).status_code == 201
    assert post_event(anon_client, event_data(camera["id"], track_id=None)).status_code == 201
    assert event_count(db_session) == 2


def test_no_suppression_outside_window(anon_client, camera, db_session):
    start = datetime.now(UTC) - timedelta(minutes=5)
    late = start + timedelta(seconds=31)
    assert post_event(anon_client, event_data(camera["id"], timestamp=_iso(start))).status_code == 201
    assert post_event(anon_client, event_data(camera["id"], timestamp=_iso(late))).status_code == 201
    assert event_count(db_session) == 2


def test_future_timestamp_uses_server_time(anon_client, camera):
    future = datetime.now(UTC) + timedelta(minutes=10)
    before = datetime.now(UTC)
    response = post_event(anon_client, event_data(camera["id"], timestamp=_iso(future)))
    after = datetime.now(UTC)

    assert response.status_code == 201
    created_at = datetime.fromisoformat(response.json()["created_at"])
    assert before - timedelta(seconds=1) <= created_at <= after + timedelta(seconds=1)


def test_slightly_future_timestamp_kept(anon_client, camera):
    near = (datetime.now(UTC) + timedelta(seconds=30)).replace(microsecond=0)
    response = post_event(anon_client, event_data(camera["id"], timestamp=_iso(near)))
    assert response.json()["created_at"] == _iso(near)


def test_timestamp_with_offset_converted_to_utc(anon_client, camera):
    response = post_event(
        anon_client, event_data(camera["id"], timestamp="2026-11-20T13:02:17+03:00")
    )
    assert response.json()["created_at"] == "2026-11-20T10:02:17Z"


@pytest.mark.parametrize(
    "overrides, field",
    [
        ({"bbox": [0.5, 0.2, 0.4, 0.9]}, "bbox"),
        ({"bbox": [0.1, 0.9, 0.4, 0.2]}, "bbox"),
        ({"bbox": [0.1, 0.2, 1.2, 0.9]}, "bbox"),
        ({"bbox": [0.1, 0.2, 0.4]}, "bbox"),
        ({"type": "smoke_fire"}, "type"),
        ({"confidence": 1.5}, "confidence"),
        ({"timestamp": "2026-11-20T10:02:17"}, "timestamp"),
        ({"event_id": "olay-1"}, "event_id"),
    ],
)
def test_invalid_data_422(anon_client, camera, db_session, overrides, field):
    response = post_event(anon_client, event_data(camera["id"], **overrides))
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"][:3] == ["body", "data", field]
    assert event_count(db_session) == 0


def test_malformed_json_422(anon_client, camera):
    response = post_event(anon_client, "{bozuk")
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"][:2] == ["body", "data"]


def test_missing_data_422(anon_client):
    response = anon_client.post("/api/internal/events", headers={"X-API-Key": API_KEY})
    assert response.status_code == 422


def test_unknown_camera_422(anon_client, camera):
    response = post_event(anon_client, event_data(9999))
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "data", "camera_id"]


def test_inactive_camera_422(anon_client, client, camera):
    client.patch(f"/api/cameras/{camera['id']}", json={"is_active": False})
    response = post_event(anon_client, event_data(camera["id"]))
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "data", "camera_id"]


def test_zone_of_other_camera_422(anon_client, client, camera, second_camera):
    zone = client.post(
        "/api/zones",
        json={
            "camera_id": second_camera["id"],
            "name": "Rampa",
            "rule_type": "ppe_helmet",
            "polygon": [[0, 0], [1, 0], [1, 1]],
        },
    ).json()
    response = post_event(anon_client, event_data(camera["id"], zone_id=zone["id"]))
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "data", "zone_id"]

    response = post_event(anon_client, event_data(second_camera["id"], zone_id=zone["id"]))
    assert response.status_code == 201
    assert response.json()["zone"] == {"id": zone["id"], "name": "Rampa"}


def test_unknown_zone_422(anon_client, camera):
    response = post_event(anon_client, event_data(camera["id"], zone_id=9999))
    assert response.status_code == 422


def test_non_jpeg_content_type_422(anon_client, camera, db_session):
    response = post_event(anon_client, event_data(camera["id"]), ("a.png", PNG, "image/png"))
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "snapshot"]
    assert event_count(db_session) == 0


def test_jpeg_header_with_other_content_422(anon_client, camera, db_session):
    response = post_event(anon_client, event_data(camera["id"]), ("a.jpg", PNG, "image/jpeg"))
    assert response.status_code == 422
    assert event_count(db_session) == 0


def test_snapshot_over_limit_413(anon_client, camera, db_session, internal_settings):
    big = JPEG + b"\x00" * (MAX_SNAPSHOT_BYTES + 1 - len(JPEG))
    response = post_event(anon_client, event_data(camera["id"]), ("a.jpg", big, "image/jpeg"))
    assert response.status_code == 413
    assert event_count(db_session) == 0
    assert not (internal_settings / "snapshots").exists()


def test_snapshot_at_limit_accepted(anon_client, camera):
    exact = JPEG + b"\x00" * (MAX_SNAPSHOT_BYTES - len(JPEG))
    response = post_event(anon_client, event_data(camera["id"]), ("a.jpg", exact, "image/jpeg"))
    assert response.status_code == 201


def test_snapshot_write_failure_still_saves_event(
    anon_client, camera, db_session, monkeypatch, tmp_path
):
    blocker = tmp_path / "dosya"
    blocker.write_text("klasör değil")
    monkeypatch.setattr(settings, "media_dir", blocker)

    response = post_event(anon_client, event_data(camera["id"]), ("a.jpg", JPEG, "image/jpeg"))

    assert response.status_code == 201
    assert response.json()["snapshot_url"] is None
    assert event_count(db_session) == 1


def test_internal_cameras_active_only_with_password(anon_client, client, camera, second_camera):
    client.patch(f"/api/cameras/{second_camera['id']}", json={"is_active": False})

    response = anon_client.get("/api/internal/cameras", headers={"X-API-Key": API_KEY})

    assert response.status_code == 200
    assert response.json() == [
        {
            "id": camera["id"],
            "stream_url": "rtsp://admin:gizli123@10.0.1.11/stream",
            "is_active": True,
            "checks": ["helmet"],
            "zones": [],
        }
    ]


def test_internal_cameras_return_checks(anon_client, client, camera, second_camera):
    client.patch(f"/api/cameras/{second_camera['id']}", json={"checks": ["vest", "helmet"]})

    response = anon_client.get("/api/internal/cameras", headers={"X-API-Key": API_KEY})

    assert [item["checks"] for item in response.json()] == [["helmet"], ["helmet", "vest"]]


def make_zone(client: TestClient, camera_id: int, name: str, rule_type: str = "restricted", polygon=None) -> dict:
    response = client.post(
        "/api/zones",
        json={
            "camera_id": camera_id,
            "name": name,
            "rule_type": rule_type,
            "polygon": polygon or [[0.1, 0.2], [0.6, 0.2], [0.6, 0.9]],
        },
    )
    assert response.status_code == 201
    return response.json()


def internal_cameras(anon_client: TestClient) -> list[dict]:
    response = anon_client.get("/api/internal/cameras", headers={"X-API-Key": API_KEY})
    assert response.status_code == 200
    return response.json()


def test_internal_cameras_only_active_zones_by_id(anon_client, client, camera):
    first = make_zone(client, camera["id"], "A")
    second = make_zone(client, camera["id"], "B")
    third = make_zone(client, camera["id"], "C")
    assert client.delete(f"/api/zones/{second['id']}").status_code == 204

    body = internal_cameras(anon_client)

    assert [zone["id"] for zone in body[0]["zones"]] == [first["id"], third["id"]]
    assert [zone["name"] for zone in body[0]["zones"]] == ["A", "C"]


def test_internal_cameras_without_zones_empty_list(anon_client, camera, second_camera, client):
    make_zone(client, second_camera["id"], "Rampa")

    body = internal_cameras(anon_client)

    by_id = {item["id"]: item for item in body}
    assert by_id[camera["id"]]["zones"] == []
    assert len(by_id[second_camera["id"]]["zones"]) == 1


def test_internal_cameras_mixed_rule_types_as_strings(anon_client, client, camera):
    make_zone(client, camera["id"], "Yasak", "restricted")
    make_zone(client, camera["id"], "Baret", "ppe_helmet")

    zones = internal_cameras(anon_client)[0]["zones"]

    assert [zone["rule_type"] for zone in zones] == ["restricted", "ppe_helmet"]
    assert all(type(zone["rule_type"]) is str for zone in zones)
    assert set(zones[0]) == {"id", "name", "polygon", "rule_type"}


def test_internal_cameras_polygon_unchanged(anon_client, client, camera):
    polygon = [[0.125, 0.25], [0.5, 0.0], [1, 0.75], [0.0, 1.0]]
    make_zone(client, camera["id"], "Şekil", polygon=polygon)

    assert internal_cameras(anon_client)[0]["zones"][0]["polygon"] == polygon


def test_internal_cameras_deleted_zone_disappears(anon_client, client, camera):
    zone = make_zone(client, camera["id"], "Geçici")
    assert len(internal_cameras(anon_client)[0]["zones"]) == 1

    assert client.delete(f"/api/zones/{zone['id']}").status_code == 204

    assert internal_cameras(anon_client)[0]["zones"] == []


def test_internal_cameras_zone_moved_to_other_camera(
    anon_client, client, camera, second_camera, db_session
):
    zone = make_zone(client, camera["id"], "Taşınan")

    db_session.get(Zone, zone["id"]).camera_id = second_camera["id"]
    db_session.commit()

    by_id = {item["id"]: item for item in internal_cameras(anon_client)}
    assert by_id[camera["id"]]["zones"] == []
    assert [z["id"] for z in by_id[second_camera["id"]]["zones"]] == [zone["id"]]


def test_internal_cameras_keeps_inactive_zone_data(anon_client, client, camera, db_session):
    zone = make_zone(client, camera["id"], "Pasif")
    make_zone(client, camera["id"], "Aktif")
    assert client.delete(f"/api/zones/{zone['id']}").status_code == 204

    internal_cameras(anon_client)
    internal_cameras(anon_client)

    db_session.expire_all()
    stored = db_session.get(Zone, zone["id"])
    assert stored.is_active is False
    assert stored.camera_id == camera["id"]


def test_internal_cameras_inactive_camera_and_no_key(anon_client, client, camera, second_camera):
    make_zone(client, second_camera["id"], "Rampa")
    client.patch(f"/api/cameras/{second_camera['id']}", json={"is_active": False})

    body = internal_cameras(anon_client)

    assert [item["id"] for item in body] == [camera["id"]]
    assert anon_client.get("/api/internal/cameras").status_code == 401


def test_internal_event_still_accepted_for_inactive_zone(anon_client, client, camera):
    zone = make_zone(client, camera["id"], "Silinecek")
    client.delete(f"/api/zones/{zone['id']}")

    response = post_event(anon_client, event_data(camera["id"], zone_id=zone["id"]))

    assert response.status_code == 201
