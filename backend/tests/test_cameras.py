import httpx
import pytest

from app.core.config import settings
from app.models import Camera
from app.schemas.camera import mask_stream_url
from app.services import agent_status


@pytest.fixture(autouse=True)
def no_detector(monkeypatch):
    """Geliştiricinin `.env`'indeki dedektör adresiyle liste testleri ağa çıkmasın."""
    monkeypatch.setattr(settings, "detector_stream_url", "")
    monkeypatch.setattr(settings, "detector_stream_key", "")


def fake_detector(monkeypatch, handler) -> tuple[list[httpx.Request], list[float]]:
    """Sahte `/health`: gelen istekleri ve istemcinin zaman aşımlarını kaydeder."""
    requests: list[httpx.Request] = []
    timeouts: list[float] = []

    def record(request):
        requests.append(request)
        return handler(request)

    def client(timeout):
        timeouts.append(timeout)
        return httpx.Client(transport=httpx.MockTransport(record))

    monkeypatch.setattr(settings, "detector_stream_url", "http://dedektor:8001")
    monkeypatch.setattr(agent_status, "health_client", client)
    return requests, timeouts


def health(*cameras: tuple[int, bool]) -> dict:
    return {
        "cameras": [
            {"camera_id": cid, "online": online, "fps": 25.0 if online else 0.0,
             "frames_processed": 1, "events_sent": 0}
            for cid, online in cameras
        ]
    }


def add_cameras(db_session, *active: bool) -> list[int]:
    cameras = [Camera(name=f"K{i}", area="Üretim", stream_url=None, is_active=a)
               for i, a in enumerate(active)]
    db_session.add_all(cameras)
    db_session.commit()
    return [camera.id for camera in cameras]


def online_by_id(client) -> dict[int, bool | None]:
    response = client.get("/api/cameras")
    assert response.status_code == 200
    return {item["id"]: item["online"] for item in response.json()["items"]}


def test_create_camera_returns_code_and_masked_url(camera):
    assert camera["code"] == f"KAM-{camera['id']:02d}"
    assert camera["stream_url"] == "rtsp://admin:***@10.0.1.11/stream"
    assert camera["is_active"] is True
    assert camera["created_at"].endswith("Z")


def test_create_camera_requires_fields(client):
    response = client.post("/api/cameras", json={"name": "Eksik"})
    assert response.status_code == 422


def test_create_camera_rejects_long_area(client):
    response = client.post(
        "/api/cameras", json={"name": "K", "area": "x" * 51, "stream_url": "video.mp4"}
    )
    assert response.status_code == 422


def test_list_cameras_envelope(client, camera):
    client.post("/api/cameras", json={"name": "Depo", "area": "Depo", "stream_url": "depo.mp4"})
    response = client.get("/api/cameras", params={"limit": 1})
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert body["limit"] == 1
    assert body["offset"] == 0
    assert len(body["items"]) == 1
    assert body["items"][0]["stream_url"] == "rtsp://admin:***@10.0.1.11/stream"


def test_list_cameras_limit_bounds(client):
    assert client.get("/api/cameras", params={"limit": 201}).status_code == 422
    assert client.get("/api/cameras", params={"offset": -1}).status_code == 422


def test_patch_without_stream_url_keeps_old(client, db_session, camera):
    response = client.patch(f"/api/cameras/{camera['id']}", json={"name": "Yeni Ad"})
    assert response.status_code == 200
    assert response.json()["name"] == "Yeni Ad"
    stored = db_session.get(Camera, camera["id"])
    assert stored.stream_url == "rtsp://admin:gizli123@10.0.1.11/stream"


def test_patch_with_masked_stream_url_keeps_old(client, db_session, camera):
    response = client.patch(
        f"/api/cameras/{camera['id']}", json={"stream_url": camera["stream_url"]}
    )
    assert response.status_code == 200
    stored = db_session.get(Camera, camera["id"])
    assert stored.stream_url == "rtsp://admin:gizli123@10.0.1.11/stream"


def test_patch_with_new_stream_url_replaces(client, db_session, camera):
    response = client.patch(
        f"/api/cameras/{camera['id']}", json={"stream_url": "rtsp://op:yeni@10.0.1.12/s"}
    )
    assert response.json()["stream_url"] == "rtsp://op:***@10.0.1.12/s"
    stored = db_session.get(Camera, camera["id"])
    assert stored.stream_url == "rtsp://op:yeni@10.0.1.12/s"


def test_create_with_masked_stream_url_returns_422(client):
    response = client.post(
        "/api/cameras",
        json={"name": "K", "area": "Depo", "stream_url": "rtsp://admin:***@10.0.1.11/stream"},
    )
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "stream_url"]


def test_patch_with_other_masked_stream_url_returns_422(client, db_session, camera):
    response = client.patch(
        f"/api/cameras/{camera['id']}", json={"stream_url": "rtsp://admin:***@10.0.1.99/stream"}
    )
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "stream_url"]
    stored = db_session.get(Camera, camera["id"])
    assert stored.stream_url == "rtsp://admin:gizli123@10.0.1.11/stream"


def test_patch_deactivate(client, camera):
    response = client.patch(f"/api/cameras/{camera['id']}", json={"is_active": False})
    assert response.json()["is_active"] is False


def test_patch_rejects_null_for_required_field(client, camera):
    response = client.patch(f"/api/cameras/{camera['id']}", json={"name": None})
    assert response.status_code == 422


def test_patch_missing_camera_returns_404(client):
    assert client.patch("/api/cameras/999", json={"name": "X"}).status_code == 404


def test_mask_stream_url_cases():
    assert mask_stream_url(None) is None
    assert mask_stream_url("videos/pres.mp4") == "videos/pres.mp4"
    assert mask_stream_url("rtsp://10.0.1.11/stream") == "rtsp://10.0.1.11/stream"
    assert mask_stream_url("rtsp://u:p@h:554/s?x=1") == "rtsp://u:***@h:554/s?x=1"


def test_list_online_from_detector_health(client, db_session, monkeypatch):
    up, down, missing = add_cameras(db_session, True, True, True)
    requests, timeouts = fake_detector(
        monkeypatch, lambda request: httpx.Response(200, json=health((up, True), (down, False)))
    )

    assert online_by_id(client) == {up: True, down: False, missing: False}
    [request] = requests
    assert str(request.url) == "http://dedektor:8001/health"
    assert timeouts == [agent_status.CAMERA_LIST_HEALTH_TIMEOUT_SECONDS]


def test_list_inactive_camera_is_offline(client, db_session, monkeypatch):
    active, inactive = add_cameras(db_session, True, False)
    fake_detector(
        monkeypatch,
        lambda request: httpx.Response(200, json=health((active, True), (inactive, True))),
    )

    assert online_by_id(client) == {active: True, inactive: False}


def test_list_without_detector_url_online_null(client, db_session):
    active, inactive = add_cameras(db_session, True, False)

    assert online_by_id(client) == {active: None, inactive: False}


def _unreachable(request):
    raise httpx.ConnectError("bağlantı reddedildi")


@pytest.mark.parametrize(
    "handler",
    [
        _unreachable,
        lambda request: httpx.Response(401, json={"detail": "API anahtarı geçersiz"}),
        lambda request: httpx.Response(200, json={"status": "ok"}),
    ],
)
def test_list_with_unusable_detector_online_null(client, db_session, monkeypatch, handler):
    [camera_id] = add_cameras(db_session, True)
    fake_detector(monkeypatch, handler)

    assert online_by_id(client) == {camera_id: None}


def test_list_skips_detector_when_no_active_camera(client, db_session, monkeypatch):
    [camera_id] = add_cameras(db_session, False)
    requests, _ = fake_detector(monkeypatch, lambda request: httpx.Response(200, json=health()))

    assert online_by_id(client) == {camera_id: False}
    assert requests == []


def test_list_caches_detector_health(client, db_session, monkeypatch):
    [camera_id] = add_cameras(db_session, True)
    states = iter([True, False])
    requests, _ = fake_detector(
        monkeypatch,
        lambda request: httpx.Response(200, json=health((camera_id, next(states)))),
    )
    now = [1000.0]
    monkeypatch.setattr(agent_status, "monotonic", lambda: now[0])

    assert online_by_id(client) == {camera_id: True}
    now[0] += agent_status.HEALTH_CACHE_SECONDS - 0.1
    assert online_by_id(client) == {camera_id: True}
    assert len(requests) == 1

    now[0] += 0.2
    assert online_by_id(client) == {camera_id: False}
    assert len(requests) == 2


def test_list_caches_unreachable_detector(client, db_session, monkeypatch):
    [camera_id] = add_cameras(db_session, True)
    requests, _ = fake_detector(monkeypatch, _unreachable)

    assert online_by_id(client) == {camera_id: None}
    assert online_by_id(client) == {camera_id: None}
    assert len(requests) == 1


def test_list_cache_follows_detector_url(client, db_session, monkeypatch):
    [camera_id] = add_cameras(db_session, True)
    requests, _ = fake_detector(
        monkeypatch, lambda request: httpx.Response(200, json=health((camera_id, True)))
    )
    assert online_by_id(client) == {camera_id: True}

    monkeypatch.setattr(settings, "detector_stream_url", "")

    assert online_by_id(client) == {camera_id: None}
    assert len(requests) == 1


def test_create_and_patch_responses_have_no_online(client, camera):
    assert "online" not in camera
    response = client.patch(f"/api/cameras/{camera['id']}", json={"name": "Yeni"})
    assert "online" not in response.json()


def camera_payload(**extra) -> dict:
    return {"name": "Kapı", "area": "Depo", "stream_url": "rtsp://10.0.1.20/stream", **extra}


def test_create_camera_checks_default_to_helmet(client, camera):
    assert camera["checks"] == ["helmet"]


def test_create_camera_with_helmet_and_vest(client):
    response = client.post("/api/cameras", json=camera_payload(checks=["helmet", "vest"]))
    assert response.status_code == 201
    assert response.json()["checks"] == ["helmet", "vest"]


def test_create_camera_with_vest_only(client):
    response = client.post("/api/cameras", json=camera_payload(checks=["vest"]))
    assert response.json()["checks"] == ["vest"]


@pytest.mark.parametrize("checks", [[], None, ["gloves"], ["helmet", "gloves"], "helmet"])
def test_create_camera_rejects_invalid_checks(client, checks):
    response = client.post("/api/cameras", json=camera_payload(checks=checks))
    assert response.status_code == 422


def test_create_camera_normalizes_checks(client):
    response = client.post(
        "/api/cameras", json=camera_payload(checks=["vest", "vest", "helmet", "helmet"])
    )
    assert response.json()["checks"] == ["helmet", "vest"]


def test_checks_are_stored_as_plain_strings(client, db_session):
    response = client.post("/api/cameras", json=camera_payload(checks=["vest", "helmet"]))
    stored = db_session.get(Camera, response.json()["id"])
    assert stored.checks == ["helmet", "vest"]
    assert all(type(item) is str for item in stored.checks)


def test_camera_without_checks_gets_default_in_db(db_session):
    stored = Camera(name="K", area="Depo", stream_url=None)
    db_session.add(stored)
    db_session.commit()
    db_session.refresh(stored)
    assert stored.checks == ["helmet"]


def test_patch_changes_checks(client, camera):
    response = client.patch(f"/api/cameras/{camera['id']}", json={"checks": ["vest", "helmet"]})
    assert response.status_code == 200
    assert response.json()["checks"] == ["helmet", "vest"]
    assert client.get("/api/cameras").json()["items"][0]["checks"] == ["helmet", "vest"]


def test_patch_normalizes_checks(client, camera):
    response = client.patch(f"/api/cameras/{camera['id']}", json={"checks": ["vest", "vest"]})
    assert response.json()["checks"] == ["vest"]


def test_patch_without_checks_keeps_them(client):
    created = client.post("/api/cameras", json=camera_payload(checks=["helmet", "vest"])).json()
    response = client.patch(f"/api/cameras/{created['id']}", json={"name": "Yeni ad"})
    assert response.json()["checks"] == ["helmet", "vest"]


@pytest.mark.parametrize("checks", [None, [], ["gloves"]])
def test_patch_rejects_invalid_checks(client, camera, checks):
    response = client.patch(f"/api/cameras/{camera['id']}", json={"checks": checks})
    assert response.status_code == 422
    assert client.get("/api/cameras").json()["items"][0]["checks"] == ["helmet"]
