"""Olayların gideceği yer.

- JsonlSink: backend hazır değilken olayları satır satır dosyaya yazar.
- HttpSink:  POST /api/internal/events ucuna multipart olarak gönderir.

İkisi de arka planda bir kuyrukla çalışır; ağ yavaş olsa bile
kamera işleme döngüsü beklemez.
"""

from __future__ import annotations

import json
import logging
import queue
import threading
import time
from pathlib import Path

import requests

from .config import SinkConfig
from .events import ViolationEvent

log = logging.getLogger(__name__)

_STOP = object()


class _QueuedSink:
    def __init__(self, maxsize: int = 1000):
        self._queue: queue.Queue = queue.Queue(maxsize=maxsize)
        self._thread = threading.Thread(target=self._run, name=type(self).__name__, daemon=True)
        self._thread.start()

    def submit(self, event: ViolationEvent, snapshot: bytes | None) -> None:
        try:
            self._queue.put_nowait((event, snapshot))
        except queue.Full:
            log.error("Olay kuyruğu dolu, olay atlandı: %s", event.event_id)

    def close(self, timeout: float = 30.0) -> None:
        self._queue.put(_STOP)
        self._thread.join(timeout)

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            if item is _STOP:
                return
            event, snapshot = item
            try:
                self._send(event, snapshot)
            except Exception:  # bir olay hatası diğerlerini durdurmasın
                log.exception("Olay gönderilemedi: %s", event.event_id)

    def _send(self, event: ViolationEvent, snapshot: bytes | None) -> None:
        raise NotImplementedError


class JsonlSink(_QueuedSink):
    def __init__(self, path: str, snapshot_dir: str | None = None):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.snapshot_dir = Path(snapshot_dir) if snapshot_dir else None
        if self.snapshot_dir:
            self.snapshot_dir.mkdir(parents=True, exist_ok=True)
        super().__init__()

    def _send(self, event: ViolationEvent, snapshot: bytes | None) -> None:
        record = event.to_dict()
        if snapshot and self.snapshot_dir:
            img = self.snapshot_dir / f"{event.event_id}.jpg"
            img.write_bytes(snapshot)
            record["snapshot_file"] = str(img)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        log.info("Olay yazıldı: kamera=%s track=%s tür=%s",
                 event.camera_id, event.track_id, event.type)


class HttpSink(_QueuedSink):
    def __init__(self, cfg: SinkConfig):
        self.cfg = cfg
        self.session = requests.Session()
        self.session.headers["X-API-Key"] = cfg.api_key
        super().__init__()

    def _send(self, event: ViolationEvent, snapshot: bytes | None) -> None:
        data = {"data": json.dumps(event.to_dict())}
        delay = 1.0
        for attempt in range(1, self.cfg.max_retries + 1):
            files = {"snapshot": ("snapshot.jpg", snapshot, "image/jpeg")} if snapshot else None
            try:
                r = self.session.post(self.cfg.url, data=data, files=files,
                                      timeout=self.cfg.timeout_s)
            except requests.RequestException as e:
                log.warning("Bağlantı hatası (%d/%d): %s", attempt, self.cfg.max_retries, e)
            else:
                if r.ok:
                    log.info("Olay gönderildi: kamera=%s track=%s tür=%s -> %s",
                             event.camera_id, event.track_id, event.type, r.status_code)
                    return
                if 400 <= r.status_code < 500 and r.status_code != 429:
                    # İstek hatalı; tekrar denemek düzeltmez.
                    log.error("Backend olayı reddetti %s: %s", r.status_code, r.text[:300])
                    return
                log.warning("Backend hatası %s (%d/%d)", r.status_code, attempt, self.cfg.max_retries)
            if attempt < self.cfg.max_retries:
                time.sleep(delay)
                delay *= 2
        log.error("Olay %d denemede gönderilemedi: %s", self.cfg.max_retries, event.event_id)


def build_sink(cfg: SinkConfig, snapshot_dir: str | None = None) -> _QueuedSink:
    if cfg.type == "jsonl":
        return JsonlSink(cfg.path, snapshot_dir)
    if cfg.type == "http":
        return HttpSink(cfg)
    raise ValueError(f"Bilinmeyen sink türü: {cfg.type}")
