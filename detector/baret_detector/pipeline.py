"""Kamera başına çalışan işleme döngüsü: kare oku -> takip et -> ihlal -> olay."""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

import cv2
import numpy as np
from ultralytics import YOLO

from .config import AppConfig, CameraConfig
from .events import ViolationEvent
from .sinks import _QueuedSink
from .stream import FrameHub
from .violation import Detection, ViolationTracker

log = logging.getLogger(__name__)


def encode_snapshot(frame: np.ndarray, max_width: int, quality: int) -> bytes | None:
    """Tam kareyi (kutu çizmeden) küçültüp JPEG'e çevirir."""
    h, w = frame.shape[:2]
    if w > max_width:
        frame = cv2.resize(frame, (max_width, int(h * max_width / w)),
                           interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, quality])
    return buf.tobytes() if ok else None


# BGR renkler
_GREEN, _ORANGE, _RED, _WHITE = (60, 180, 60), (0, 165, 255), (0, 0, 255), (255, 255, 255)


def _label(img: np.ndarray, text: str, x: int, y: int, color, scale: float = 0.6) -> None:
    """Kutunun üstüne arka planlı yazı."""
    (tw, th), base = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, scale, 2)
    y = max(y, th + base + 2)
    cv2.rectangle(img, (x, y - th - base - 2), (x + tw + 4, y), color, -1)
    cv2.putText(img, text, (x + 2, y - base), cv2.FONT_HERSHEY_SIMPLEX, scale, _WHITE, 2,
                cv2.LINE_AA)


def draw_view(frame: np.ndarray, detections: list[Detection], tracker: ViolationTracker,
              violation_classes: dict[str, str], min_hits: int, header: str,
              max_width: int = 1280) -> np.ndarray:
    """--show penceresi için kareyi çizer.

    Yeşil: baretli. Turuncu: baretsiz görüldü, henüz kesinleşmedi (hits/min_hits).
    Kırmızı: ihlal kesinleşti, olay gönderildi.
    """
    h, w = frame.shape[:2]
    scale = min(1.0, max_width / w)
    img = cv2.resize(frame, (int(w * scale), int(h * scale))) if scale < 1 else frame.copy()
    ih, iw = img.shape[:2]

    for d in detections:
        x1, y1, x2, y2 = (int(d.bbox[0] * iw), int(d.bbox[1] * ih),
                          int(d.bbox[2] * iw), int(d.bbox[3] * ih))
        tid = "?" if d.track_id is None else d.track_id
        event_type = violation_classes.get(d.class_name)
        reported, hits = (tracker.track_status(d.track_id, event_type)
                          if event_type else (False, 0))
        if reported:
            color, text = _RED, f"#{tid} IHLAL {d.confidence:.2f}"
        elif event_type:
            color, text = _ORANGE, f"#{tid} baretsiz {hits}/{min_hits} {d.confidence:.2f}"
        else:
            color, text = _GREEN, f"#{tid} {d.class_name} {d.confidence:.2f}"
        cv2.rectangle(img, (x1, y1), (x2, y2), color, 3 if reported else 2)
        _label(img, text, x1, y1 - 2, color)

    _label(img, header, 8, 30, (40, 40, 40), 0.7)
    return img


def _is_file(source: str) -> bool:
    return Path(source).is_file()


def _open(source: str) -> cv2.VideoCapture:
    # "0", "1" gibi değerler webcam'dir.
    return cv2.VideoCapture(int(source) if source.isdigit() else source)


class CameraWorker(threading.Thread):
    def __init__(self, cam: CameraConfig, cfg: AppConfig, sink: _QueuedSink,
                 stop_event: threading.Event, show: bool = False):
        super().__init__(name=f"camera-{cam.camera_id}", daemon=True)
        self.cam = cam
        self.cfg = cfg
        self.sink = sink
        self.stop_event = stop_event
        self.events_sent = 0
        self.frames_processed = 0

        # --show: çizilmiş son kare. Pencereyi ana thread gösterir
        # (Windows'ta imshow'u yan thread'den çağırmak donmaya yol açar).
        self.show = show
        self.fps = 0.0
        self._view: np.ndarray | None = None
        self._view_lock = threading.Lock()

        # Canlı akış: izleyen varsa çizilmiş kare JPEG olarak buraya yayınlanır.
        self.stream_enabled = cfg.stream.enabled
        self.hub = FrameHub()

        # Takip durumu modelin içinde tutulduğu için her kameranın
        # kendi model nesnesi olmalı.
        self.model = YOLO(cfg.model.weights)
        self._check_classes()

        v = cfg.violation
        self.violations = ViolationTracker(
            violation_classes=cfg.model.violation_classes,
            window_frames=v.window_frames,
            min_hits=v.min_hits,
            forget_after_s=v.forget_after_s,
            dedup_s=v.dedup_s,
            dedup_radius=v.dedup_radius,
        )

    @property
    def camera_id(self) -> int:
        return self.cam.camera_id

    def take_view(self) -> np.ndarray | None:
        """Gösterilmemiş yeni kare varsa döndürür (ana thread çağırır)."""
        with self._view_lock:
            view, self._view = self._view, None
        return view

    def _check_classes(self) -> None:
        names = set(self.model.names.values())
        missing = set(self.cfg.model.violation_classes) - names
        if missing:
            raise ValueError(
                f"Modelde olmayan sınıflar: {sorted(missing)}. "
                f"Modelin sınıfları: {sorted(names)}"
            )

    # ------------------------------------------------------------------ döngü

    def run(self) -> None:
        log.info("Kamera %s başlıyor: %s", self.cam.camera_id, self.cam.source)
        cap = _open(self.cam.source)
        reconnect_delay = 1.0
        frame_idx = 0
        last_stats = time.monotonic()
        stats_frames = 0
        fps_t, fps_frames = time.monotonic(), 0

        try:
            while not self.stop_event.is_set():
                ok, frame = cap.read()
                if not ok:
                    if _is_file(self.cam.source):
                        if self.cam.loop:
                            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                            continue
                        log.info("Kamera %s: video bitti.", self.cam.camera_id)
                        break
                    # Canlı akış koptu: bekleyip yeniden bağlan.
                    log.warning("Kamera %s: akış okunamadı, %.0f sn sonra yeniden bağlanılacak.",
                                self.cam.camera_id, reconnect_delay)
                    cap.release()
                    if self.stop_event.wait(reconnect_delay):
                        break
                    reconnect_delay = min(reconnect_delay * 2, 30.0)
                    cap = _open(self.cam.source)
                    continue
                reconnect_delay = 1.0

                frame_idx += 1
                if frame_idx % self.cam.vid_stride:
                    continue

                detections = self._process(frame)
                self.frames_processed += 1
                stats_frames += 1
                fps_frames += 1

                now = time.monotonic()
                if now - fps_t >= 1.0:
                    self.fps, fps_t, fps_frames = fps_frames / (now - fps_t), now, 0
                streaming = self.stream_enabled and self.hub.wanted
                if self.show or streaming:
                    view = draw_view(
                        frame, detections, self.violations,
                        self.cfg.model.violation_classes, self.cfg.violation.min_hits,
                        header=f"Kamera {self.cam.camera_id} | {self.fps:.1f} FPS | "
                               f"olay {self.events_sent}",
                        max_width=1280 if self.show else self.cfg.stream.max_width,
                    )
                    if self.show:
                        with self._view_lock:
                            self._view = view
                    if streaming:
                        jpeg = encode_snapshot(view, self.cfg.stream.max_width,
                                               self.cfg.stream.jpeg_quality)
                        if jpeg:
                            self.hub.publish(jpeg)
                if now - last_stats >= 30:
                    log.info("Kamera %s: %.1f FPS, aktif takip %d, gönderilen olay %d",
                             self.cam.camera_id, stats_frames / (now - last_stats),
                             self.violations.active_tracks, self.events_sent)
                    last_stats, stats_frames = now, 0
        except Exception:
            log.exception("Kamera %s döngüsü hatayla durdu.", self.cam.camera_id)
        finally:
            cap.release()
            self.hub.close()
            log.info("Kamera %s durdu. İşlenen kare: %d, olay: %d, "
                     "kimlik değişimi yüzünden engellenen: %d",
                     self.cam.camera_id, self.frames_processed, self.events_sent,
                     self.violations.suppressed)

    def _process(self, frame: np.ndarray) -> list[Detection]:
        m = self.cfg.model
        result = self.model.track(
            frame, persist=True, tracker=m.tracker, imgsz=m.imgsz,
            conf=m.conf, iou=m.iou, device=m.device, verbose=False,
        )[0]

        detections = []
        boxes = result.boxes
        if boxes is not None and len(boxes):
            ids = boxes.id.int().tolist() if boxes.id is not None else [None] * len(boxes)
            for tid, cls, conf, xyxyn in zip(ids, boxes.cls.int().tolist(),
                                             boxes.conf.tolist(), boxes.xyxyn.tolist()):
                detections.append(Detection(
                    track_id=tid,
                    class_name=result.names[cls],
                    confidence=float(conf),
                    bbox=tuple(min(max(v, 0.0), 1.0) for v in xyxyn),
                ))

        for v in self.violations.update(detections, time.monotonic()):
            snap = None
            if self.cfg.snapshot.enabled:
                snap = encode_snapshot(frame, self.cfg.snapshot.max_width,
                                       self.cfg.snapshot.jpeg_quality)
            event = ViolationEvent(
                camera_id=self.cam.camera_id,
                type=v.type,
                confidence=v.confidence,
                bbox=list(v.bbox),
                track_id=v.track_id,
                model_version=m.version,
            )
            self.sink.submit(event, snap)
            self.events_sent += 1
        return detections
