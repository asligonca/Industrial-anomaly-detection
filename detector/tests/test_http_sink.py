"""HttpSink'i yerel sahte bir backend'e karşı dener."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

from baret_detector.config import SinkConfig
from baret_detector.events import ViolationEvent
from baret_detector.sinks import HttpSink


class FakeBackend(BaseHTTPRequestHandler):
    received = []
    fail_first = 0

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if FakeBackend.fail_first > 0:
            FakeBackend.fail_first -= 1
            self.send_response(503)
            self.end_headers()
            return
        FakeBackend.received.append({
            "path": self.path,
            "api_key": self.headers.get("X-API-Key"),
            "content_type": self.headers.get("Content-Type"),
            "body": body,
        })
        self.send_response(201)
        self.end_headers()

    def log_message(self, *a):
        pass


def _server():
    srv = HTTPServer(("127.0.0.1", 0), FakeBackend)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def _event():
    return ViolationEvent(camera_id=3, type="no_helmet", confidence=0.91,
                          bbox=[0.74, 0.25, 0.84, 1.0], track_id=412,
                          model_version="yolo11s-helmet-v1")


def _wait(n, timeout=10):
    end = time.time() + timeout
    while len(FakeBackend.received) < n and time.time() < end:
        time.sleep(0.05)


def test_multipart_post_with_api_key_and_snapshot():
    FakeBackend.received.clear()
    srv = _server()
    url = f"http://127.0.0.1:{srv.server_port}/api/internal/events"
    sink = HttpSink(SinkConfig(type="http", url=url, api_key="gizli", max_retries=2))
    ev = _event()
    sink.submit(ev, b"\xff\xd8fakejpeg")
    _wait(1)
    sink.close()
    srv.shutdown()

    req = FakeBackend.received[0]
    assert req["path"] == "/api/internal/events"
    assert req["api_key"] == "gizli"
    assert req["content_type"].startswith("multipart/form-data")
    assert b'name="snapshot"' in req["body"] and b"fakejpeg" in req["body"]
    # "data" alanındaki JSON'u ayıkla ve kontrol et
    part = req["body"].split(b'name="data"')[1].split(b"\r\n\r\n", 1)[1].split(b"\r\n--")[0]
    data = json.loads(part)
    assert data["camera_id"] == 3 and data["track_id"] == 412
    assert data["event_id"] == ev.event_id
    assert data["timestamp"].endswith("Z")


def test_retries_on_5xx_with_same_event_id():
    FakeBackend.received.clear()
    FakeBackend.fail_first = 1
    srv = _server()
    url = f"http://127.0.0.1:{srv.server_port}/api/internal/events"
    sink = HttpSink(SinkConfig(type="http", url=url, api_key="k", max_retries=3))
    sink.submit(_event(), None)
    _wait(1)
    sink.close()
    srv.shutdown()
    assert len(FakeBackend.received) == 1
