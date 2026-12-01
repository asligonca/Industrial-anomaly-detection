from collections.abc import Callable
from dataclasses import dataclass, field

import anyio
import httpx
import pytest
from starlette.requests import ClientDisconnect

from app.core.config import settings
from app.core.security import create_access_token
from app.services import detector_stream

MJPEG = "multipart/x-mixed-replace; boundary=baretframe"
FRAME = b"--baretframe\r\nContent-Type: image/jpeg\r\nContent-Length: 4\r\n\r\n\xff\xd8\xff\xd9\r\n"
STREAM_KEY = "akis-anahtari"


class FrameStream(httpx.AsyncByteStream):
    """Sahte MJPEG gövdesi (`limit` yoksa bitmez); kapatılıp kapatılmadığını kaydeder."""

    def __init__(self, limit: int | None = None) -> None:
        self.limit = limit
        self.closed = False

    async def __aiter__(self):
        sent = 0
        while not self.closed and (self.limit is None or sent < self.limit):
            await anyio.sleep(0.01)
            sent += 1
            yield FRAME

    async def aclose(self) -> None:
        self.closed = True


@dataclass
class FakeDetector:
    """Sahte dedektör akış sunucusu: yanıtı `handler` üretir, gelen istekler kaydedilir."""

    handler: Callable[[httpx.Request], httpx.Response] = lambda request: httpx.Response(
        200, headers={"content-type": MJPEG}, stream=FrameStream(limit=3)
    )
    requests: list[httpx.Request] = field(default_factory=list)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.handler(request)


@pytest.fixture
def detector(monkeypatch) -> FakeDetector:
    fake = FakeDetector()
    monkeypatch.setattr(settings, "detector_stream_url", "http://dedektor:8001/")
    monkeypatch.setattr(settings, "detector_stream_key", STREAM_KEY)
    monkeypatch.setattr(
        detector_stream,
        "detector_client",
        lambda: httpx.AsyncClient(transport=httpx.MockTransport(fake)),
    )
    return fake


@pytest.fixture
def token(admin_user) -> str:
    return create_access_token(admin_user)


def stream_url(camera_id: int, token: str | None) -> str:
    query = f"?token={token}" if token is not None else ""
    return f"/api/cameras/{camera_id}/stream{query}"


def test_relays_body_and_content_type(anon_client, camera, token, detector):
    response = anon_client.get(stream_url(camera["id"], token))

    assert response.status_code == 200
    assert response.headers["content-type"] == MJPEG
    assert response.headers["cache-control"] == "no-store"
    assert response.content == FRAME * 3
    [request] = detector.requests
    assert str(request.url) == f"http://dedektor:8001/stream/{camera['id']}"
    assert request.headers["X-API-Key"] == STREAM_KEY


def test_operator_can_watch(anon_client, camera, operator_user, detector):
    response = anon_client.get(stream_url(camera["id"], create_access_token(operator_user)))
    assert response.status_code == 200


def test_no_api_key_header_when_key_empty(anon_client, camera, token, detector, monkeypatch):
    monkeypatch.setattr(settings, "detector_stream_key", "")

    assert anon_client.get(stream_url(camera["id"], token)).status_code == 200
    assert "X-API-Key" not in detector.requests[0].headers


@pytest.mark.parametrize("bad_token", [None, "", "bozuk.jwt.degeri"])
def test_missing_or_invalid_token_401(anon_client, camera, detector, bad_token):
    response = anon_client.get(stream_url(camera["id"], bad_token))

    assert response.status_code == 401
    assert detector.requests == []


def test_bearer_header_alone_not_enough(client, camera, detector):
    assert client.get(stream_url(camera["id"], None)).status_code == 401


def test_unknown_camera_404(anon_client, token, detector):
    assert anon_client.get(stream_url(999, token)).status_code == 404
    assert detector.requests == []


def test_inactive_camera_404(client, anon_client, camera, token, detector):
    client.patch(f"/api/cameras/{camera['id']}", json={"is_active": False})

    assert anon_client.get(stream_url(camera["id"], token)).status_code == 404
    assert detector.requests == []


def test_stream_url_not_configured_503(anon_client, camera, token, detector, monkeypatch):
    monkeypatch.setattr(settings, "detector_stream_url", "")

    response = anon_client.get(stream_url(camera["id"], token))

    assert response.status_code == 503
    assert detector.requests == []


@pytest.mark.parametrize(
    "error", [httpx.ConnectError("bağlantı reddedildi"), httpx.ConnectTimeout("zaman aşımı")]
)
def test_detector_unreachable_503(anon_client, camera, token, detector, error):
    def unreachable(request):
        raise error

    detector.handler = unreachable

    assert anon_client.get(stream_url(camera["id"], token)).status_code == 503


@pytest.mark.parametrize(
    ("upstream_status", "expected"), [(503, 503), (404, 404), (401, 502), (500, 502)]
)
def test_detector_error_status_mapped(
    anon_client, camera, token, detector, upstream_status, expected
):
    detector.handler = lambda request: httpx.Response(
        upstream_status, json={"detail": "Kamera çalışmıyor"}
    )

    response = anon_client.get(stream_url(camera["id"], token))

    assert response.status_code == expected
    assert "Kamera çalışmıyor" not in response.text


def test_upstream_closed_after_stream_ends(anon_client, camera, token, detector):
    body = FrameStream(limit=2)
    detector.handler = lambda request: httpx.Response(
        200, headers={"content-type": MJPEG}, stream=body
    )

    response = anon_client.get(stream_url(camera["id"], token))

    assert response.content == FRAME * 2
    assert body.closed


async def _drive_until_disconnect(spec_version: str) -> tuple[FrameStream, list[dict]]:
    """Akışı ASGI düzeyinde çalıştırır; istemci ilk kareden sonra ayrılır."""
    body = FrameStream()
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, headers={"content-type": MJPEG}, stream=body)
        )
    )
    upstream = await client.send(client.build_request("GET", "http://dedektor/stream/1"), stream=True)
    response = detector_stream.UpstreamStreamingResponse(upstream, client)
    sent: list[dict] = []
    disconnected = anyio.Event()

    async def send(message):
        sent.append(message)
        if spec_version == "2.4" and message["type"] == "http.response.body" and message["body"]:
            raise OSError("istemci bağlantıyı kapattı")
        if message["type"] == "http.response.body" and message["body"]:
            disconnected.set()

    async def receive():
        await disconnected.wait()
        return {"type": "http.disconnect"}

    scope = {"type": "http", "asgi": {"version": "3.0", "spec_version": spec_version}}
    if spec_version == "2.4":
        with pytest.raises(ClientDisconnect):
            await response(scope, receive, send)
    else:
        await response(scope, receive, send)
    assert upstream.is_closed
    assert client.is_closed
    return body, sent


@pytest.mark.parametrize("spec_version", ["2.0", "2.4"])
def test_upstream_closed_when_client_disconnects(spec_version):
    body, sent = anyio.run(_drive_until_disconnect, spec_version)

    assert body.closed
    assert sent[0]["type"] == "http.response.start"
    assert (b"content-type", MJPEG.encode()) in sent[0]["headers"]
