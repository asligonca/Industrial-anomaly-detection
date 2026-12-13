"""Canlı görüntü: her kamera için kutuları çizilmiş MJPEG akışı.

Backend'in `GET /api/cameras/{id}/stream` ucu kullanıcının JWT'sini kontrol edip bu
akışı panele aynen aktarır. Böylece kamera tek yerde (dedektörde) çözülür ve panelde
tespit kutuları görünür.

Uçlar:
    GET /stream/{camera_id}    multipart/x-mixed-replace MJPEG akışı
    GET /snapshot/{camera_id}  son kare (tek JPEG)
    GET /health                kameraların durumu (çevrimiçi mi, FPS, olay sayısı)

`stream.api_key` doluysa her istekte `X-API-Key` başlığı ya da `?key=` gerekir.

Kimse izlemiyorsa kare kodlanmaz. Kamera başına kare bir kez JPEG'e çevrilir,
aynı bayt bütün izleyicilere gider.
"""

from __future__ import annotations

import json
import logging
import secrets
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING, Protocol
from urllib.parse import parse_qs, urlsplit

if TYPE_CHECKING:
    from .config import StreamConfig

log = logging.getLogger(__name__)

BOUNDARY = "baretframe"


class FrameHub:
    """Bir kameranın son JPEG karesi. Kamera thread'i yazar, izleyiciler bekleyip okur."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._jpeg: bytes | None = None
        self._seq = 0
        self._closed = False
        self._clients = 0

    @property
    def wanted(self) -> bool:
        """Kare kodlamaya değer mi (izleyen var mı)?"""
        return self._clients > 0

    def publish(self, jpeg: bytes) -> None:
        with self._cond:
            self._jpeg = jpeg
            self._seq += 1
            self._cond.notify_all()

    def close(self) -> None:
        """Kamera durdu: bekleyen izleyiciler bağlantıyı kapatsın."""
        with self._cond:
            self._closed = True
            self._cond.notify_all()

    @property
    def closed(self) -> bool:
        return self._closed

    def latest(self) -> bytes | None:
        with self._cond:
            return self._jpeg

    def current(self) -> tuple[int, bytes | None]:
        with self._cond:
            return self._seq, self._jpeg

    def wait_next(self, last_seq: int, timeout: float) -> tuple[int, bytes | None]:
        """`last_seq`'ten yeni bir kare gelene kadar bekler. Zaman aşımında aynı seq döner."""
        with self._cond:
            self._cond.wait_for(lambda: self._seq != last_seq or self._closed, timeout)
            return self._seq, self._jpeg

    def add_client(self) -> None:
        with self._cond:
            self._clients += 1

    def remove_client(self) -> None:
        with self._cond:
            self._clients -= 1


class StreamSource(Protocol):
    """Akış sunucusunun kameradan beklediği şey (CameraWorker bunu sağlar)."""

    hub: FrameHub
    fps: float
    frames_processed: int
    events_sent: int

    @property
    def camera_id(self) -> int: ...

    def is_alive(self) -> bool: ...


class StreamServer:
    def __init__(self, cfg: StreamConfig, sources: list[StreamSource]):
        self.cfg = cfg
        self.sources = {s.camera_id: s for s in sources}
        handler = type("Handler", (_Handler,), {"server_ref": self})
        self.httpd = ThreadingHTTPServer((cfg.host, cfg.port), handler)
        self.httpd.daemon_threads = True
        self._thread = threading.Thread(target=self.httpd.serve_forever,
                                        name="stream-server", daemon=True)

    @property
    def port(self) -> int:
        return self.httpd.server_address[1]

    def start(self) -> None:
        self._thread.start()
        host = self.cfg.host if self.cfg.host not in ("0.0.0.0", "") else "localhost"
        log.info("Canlı akış: http://%s:%d/stream/<kamera_id>  (durum: /health)", host, self.port)

    def stop(self) -> None:
        for s in self.sources.values():
            s.hub.close()
        self.httpd.shutdown()
        self.httpd.server_close()


class _Handler(BaseHTTPRequestHandler):
    server_ref: StreamServer
    protocol_version = "HTTP/1.1"

    # İstek loglarını sessize al; ?key= değeri loglara düşmesin.
    def log_message(self, format, *args):  # noqa: A002
        return

    # ------------------------------------------------------------------ yardımcılar

    def _send_json(self, status: int, body: dict) -> None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _authorized(self, query: dict[str, list[str]]) -> bool:
        expected = self.server_ref.cfg.api_key
        if not expected:
            return True
        given = self.headers.get("X-API-Key") or (query.get("key") or [""])[0]
        return secrets.compare_digest(given.encode(), expected.encode())

    def _source(self, raw_id: str) -> StreamSource | None:
        try:
            return self.server_ref.sources.get(int(raw_id))
        except ValueError:
            return None

    # ------------------------------------------------------------------ uçlar

    def do_GET(self) -> None:  # noqa: N802
        url = urlsplit(self.path)
        query = parse_qs(url.query)
        parts = [p for p in url.path.split("/") if p]

        if not self._authorized(query):
            self._send_json(HTTPStatus.UNAUTHORIZED, {"detail": "API anahtarı geçersiz"})
            return

        if parts == ["health"]:
            self._health()
        elif len(parts) == 2 and parts[0] in ("stream", "snapshot"):
            source = self._source(parts[1])
            if source is None:
                self._send_json(HTTPStatus.NOT_FOUND, {"detail": "Kamera bulunamadı"})
            elif parts[0] == "stream":
                self._stream(source)
            else:
                self._snapshot(source)
        else:
            self._send_json(HTTPStatus.NOT_FOUND, {"detail": "Bulunamadı"})

    def _health(self) -> None:
        self._send_json(HTTPStatus.OK, {
            "cameras": [
                {
                    "camera_id": cid,
                    "online": s.is_alive() and not s.hub.closed,
                    "fps": round(s.fps, 1),
                    "frames_processed": s.frames_processed,
                    "events_sent": s.events_sent,
                    "restricted_zones": len(getattr(getattr(s, "zone_monitor", None),
                                                    "zones", [])),
                }
                for cid, s in sorted(self.server_ref.sources.items())
            ]
        })

    def _snapshot(self, source: StreamSource) -> None:
        # Kimse izlemiyorsa kare kodlanmıyor; kısa süre izleyici gibi davranıp bekle.
        source.hub.add_client()
        try:
            jpeg = source.hub.latest()
            if jpeg is None and not source.hub.closed:
                _, jpeg = source.hub.wait_next(0, timeout=3.0)
        finally:
            source.hub.remove_client()
        if jpeg is None:
            self._send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"detail": "Henüz kare yok"})
            return
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(jpeg)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(jpeg)

    def _stream(self, source: StreamSource) -> None:
        if source.hub.closed:
            self._send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"detail": "Kamera çalışmıyor"})
            return

        min_interval = 1.0 / self.server_ref.cfg.max_fps if self.server_ref.cfg.max_fps else 0
        self.close_connection = True
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", f"multipart/x-mixed-replace; boundary={BOUNDARY}")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()

        source.hub.add_client()
        seq, last_sent = 0, 0.0
        try:
            while not source.hub.closed:
                seq, jpeg = source.hub.wait_next(seq, timeout=5.0)
                if jpeg is None:
                    continue
                wait = min_interval - (time.monotonic() - last_sent)
                if wait > 0:
                    time.sleep(wait)
                    seq, jpeg = source.hub.current()  # beklerken gelen en yeni kare
                self.wfile.write(
                    f"--{BOUNDARY}\r\nContent-Type: image/jpeg\r\n"
                    f"Content-Length: {len(jpeg)}\r\n\r\n".encode()
                )
                self.wfile.write(jpeg)
                self.wfile.write(b"\r\n")
                self.wfile.flush()
                last_sent = time.monotonic()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass  # izleyici sekmeyi kapattı
        finally:
            source.hub.remove_client()
