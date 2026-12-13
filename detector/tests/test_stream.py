import threading
import time

import pytest
import requests

from baret_detector.config import StreamConfig
from baret_detector.stream import BOUNDARY, FrameHub, StreamServer

JPEG_A = b"\xff\xd8fake-a\xff\xd9"
JPEG_B = b"\xff\xd8fake-b\xff\xd9"


class FakeCamera:
    """CameraWorker yerine: izleyici gelince kare yayınlayan sahte kamera."""

    def __init__(self, camera_id: int):
        self.camera_id = camera_id
        self.hub = FrameHub()
        self.fps = 12.5
        self.frames_processed = 100
        self.events_sent = 2
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        frames = [JPEG_A, JPEG_B]
        i = 0
        while not self._stop.is_set():
            if self.hub.wanted:          # gerçek kamera gibi: izleyen yoksa kodlama
                self.hub.publish(frames[i % 2])
                i += 1
            time.sleep(0.02)

    def is_alive(self):
        return not self._stop.is_set()

    def stop(self):
        self._stop.set()
        self.hub.close()


@pytest.fixture
def server_factory():
    made = []

    def make(api_key=None):
        cam = FakeCamera(1)
        cfg = StreamConfig(enabled=True, host="127.0.0.1", port=0, api_key=api_key, max_fps=0)
        srv = StreamServer(cfg, [cam])
        srv.start()
        made.append((srv, cam))
        return srv, cam, f"http://127.0.0.1:{srv.port}"

    yield make
    for srv, cam in made:
        cam.stop()
        srv.stop()


def read_frames(resp, n):
    """MJPEG akışından n kare okur."""
    buf, frames = b"", []
    for chunk in resp.iter_content(256):
        buf += chunk
        while True:
            start = buf.find(b"\xff\xd8")
            end = buf.find(b"\xff\xd9", start + 2)
            if start < 0 or end < 0:
                break
            frames.append(buf[start:end + 2])
            buf = buf[end + 2:]
        if len(frames) >= n:
            return frames
    return frames


def test_stream_sends_mjpeg_frames(server_factory):
    _, _, base = server_factory()
    with requests.get(f"{base}/stream/1", stream=True, timeout=5) as r:
        assert r.status_code == 200
        assert r.headers["Content-Type"] == f"multipart/x-mixed-replace; boundary={BOUNDARY}"
        frames = read_frames(r, 4)
    assert len(frames) >= 4                  # bir okumada birden çok kare gelebilir
    assert set(frames) == {JPEG_A, JPEG_B}   # kareler değişiyor, aynısı tekrar etmiyor


def test_no_frames_encoded_without_viewers(server_factory):
    _, cam, base = server_factory()
    time.sleep(0.2)
    assert cam.hub.latest() is None          # kimse izlemedi, kare üretilmedi
    with requests.get(f"{base}/stream/1", stream=True, timeout=5) as r:
        read_frames(r, 1)
    time.sleep(0.2)
    assert not cam.hub.wanted                # izleyici gidince sayaç sıfırlandı


def test_snapshot_returns_single_jpeg(server_factory):
    _, _, base = server_factory()
    r = requests.get(f"{base}/snapshot/1", timeout=5)
    assert r.status_code == 200
    assert r.headers["Content-Type"] == "image/jpeg"
    assert r.content in (JPEG_A, JPEG_B)


def test_unknown_camera_is_404(server_factory):
    _, _, base = server_factory()
    assert requests.get(f"{base}/stream/99", timeout=5).status_code == 404
    assert requests.get(f"{base}/stream/abc", timeout=5).status_code == 404


def test_health_lists_cameras(server_factory):
    _, _, base = server_factory()
    body = requests.get(f"{base}/health", timeout=5).json()
    assert body == {"cameras": [{"camera_id": 1, "online": True, "fps": 12.5,
                                 "frames_processed": 100, "events_sent": 2,
                                 "restricted_zones": 0}]}


def test_api_key_required_when_set(server_factory):
    _, _, base = server_factory(api_key="gizli-anahtar")
    assert requests.get(f"{base}/health", timeout=5).status_code == 401
    assert requests.get(f"{base}/health", headers={"X-API-Key": "yanlis"},
                        timeout=5).status_code == 401
    assert requests.get(f"{base}/health", headers={"X-API-Key": "gizli-anahtar"},
                        timeout=5).status_code == 200
    assert requests.get(f"{base}/snapshot/1?key=gizli-anahtar", timeout=5).status_code == 200


def test_stream_ends_when_camera_stops(server_factory):
    _, cam, base = server_factory()
    with requests.get(f"{base}/stream/1", stream=True, timeout=5) as r:
        read_frames(r, 1)
        cam.stop()
        # Kamera durunca sunucu bağlantıyı kapatır; okuma bitmeli, takılmamalı.
        t = time.monotonic()
        for _ in r.iter_content(1024):
            pass
        assert time.monotonic() - t < 7
    assert requests.get(f"{base}/stream/1", timeout=5).status_code == 503
