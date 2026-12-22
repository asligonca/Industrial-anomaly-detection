"""Kamera başına çalışan işleme döngüsü: kare oku -> takip et -> ihlal -> olay."""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

import cv2
import numpy as np
from ultralytics import YOLO

from .config import AppConfig, CameraConfig, VestConfig
from .events import ViolationEvent
from .sinks import _QueuedSink
from .stream import FrameHub
from .vest import EVENT_TYPE as VEST_EVENT_TYPE
from .vest import VestMonitor
from .violation import Detection, ViolationTracker
from .zones import EVENT_TYPE as ZONE_EVENT_TYPE
from .zones import ZoneMonitor, ZoneSource, foot_point

log = logging.getLogger(__name__)

_COCO_PERSON = 0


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
_GRAY = (170, 170, 170)


def _label(img: np.ndarray, text: str, x: int, y: int, color, scale: float = 0.6) -> None:
    """Kutunun üstüne arka planlı yazı."""
    (tw, th), base = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, scale, 2)
    y = max(y, th + base + 2)
    cv2.rectangle(img, (x, y - th - base - 2), (x + tw + 4, y), color, -1)
    cv2.putText(img, text, (x + 2, y - base), cv2.FONT_HERSHEY_SIMPLEX, scale, _WHITE, 2,
                cv2.LINE_AA)


_ASCII = str.maketrans("çğıöşüÇĞİÖŞÜâîû", "cgiosuCGIOSUaiu")


def _ascii(text: str) -> str:
    """OpenCV'nin yazı tipi Türkçe harfleri basamıyor ('?' çıkar)."""
    return text.translate(_ASCII).encode("ascii", "replace").decode()


def _draw_zones(img: np.ndarray, monitor: ZoneMonitor) -> None:
    """Yasaklı bölgeler: yarı saydam kırmızı alan, kenar çizgisi ve adı."""
    ih, iw = img.shape[:2]
    polys = [np.array([[int(x * iw), int(y * ih)] for x, y in z.polygon], np.int32)
             for z in monitor.zones]
    overlay = img.copy()
    for p in polys:
        cv2.fillPoly(overlay, [p], _RED)
    cv2.addWeighted(overlay, 0.18, img, 0.82, 0, dst=img)
    for z, p in zip(monitor.zones, polys):
        cv2.polylines(img, [p], True, _RED, 2, cv2.LINE_AA)
        x, y = p[:, 0].min(), p[:, 1].min()
        _label(img, f"YASAK: {_ascii(z.name)}", int(x) + 2, int(y) + 22, (0, 0, 160), 0.5)


def _draw_persons(img: np.ndarray, persons: list[Detection], monitor: ZoneMonitor | None,
                  vest: VestMonitor | None = None) -> None:
    """Kişiler: sorun yoksa ince gri (yelekliyse yeşil); bölgede ya da yeleksizse
    turuncu sayaç, kesinleşince kırmızı."""
    ih, iw = img.shape[:2]
    zones_on = monitor is not None and monitor.active
    for d in persons:
        x1, y1, x2, y2 = (int(d.bbox[0] * iw), int(d.bbox[1] * ih),
                          int(d.bbox[2] * iw), int(d.bbox[3] * ih))
        texts, worst = [], 0                       # 0: sorun yok, 1: sayılıyor, 2: kesinleşti
        if zones_on:
            zone, reported, hits = monitor.status(d.track_id)
            if zone is not None and (hits or reported):
                texts.append("YASAK BOLGE" if reported else f"bolgede {hits}/{monitor.min_hits}")
                worst = max(worst, 2 if reported else 1)
                fxn, fyn = foot_point(d.bbox)
                cv2.circle(img, (int(fxn * iw), int(fyn * ih)), 5,
                           _RED if reported else _ORANGE, -1)
        has_vest = None
        if vest is not None:
            has_vest, reported, hits = vest.status(d.track_id)
            if reported:
                texts.append("YELEK YOK")
                worst = 2
            elif has_vest is False and hits:
                texts.append(f"yeleksiz {hits}/{vest.min_hits}")
                worst = max(worst, 1)
        if worst == 0:
            cv2.rectangle(img, (x1, y1), (x2, y2), _GREEN if has_vest else _GRAY,
                          2 if has_vest else 1)
            continue
        color = _RED if worst == 2 else _ORANGE
        cv2.rectangle(img, (x1, y1), (x2, y2), color, 3 if worst == 2 else 2)
        # Kutunun altına; karenin dibindeyse kutunun içine, alt kenara.
        _label(img, f"#{d.track_id} " + " | ".join(texts), x1,
               y2 + 22 if y2 + 22 < ih else y2 - 6, color, 0.55)


def draw_view(frame: np.ndarray, detections: list[Detection], tracker: ViolationTracker,
              violation_classes: dict[str, str], min_hits: int, header: str,
              max_width: int = 1280, persons: list[Detection] | None = None,
              zone_monitor: ZoneMonitor | None = None,
              vest_monitor: VestMonitor | None = None) -> np.ndarray:
    """--show penceresi ve canlı akış için kareyi çizer.

    Yeşil: baretli. Turuncu: baretsiz görüldü, henüz kesinleşmedi (hits/min_hits).
    Kırmızı: ihlal kesinleşti, olay gönderildi. Yasaklı bölgeler kırmızı alanla,
    bölgedeki kişiler ayak noktasıyla gösterilir.
    """
    h, w = frame.shape[:2]
    scale = min(1.0, max_width / w)
    img = cv2.resize(frame, (int(w * scale), int(h * scale))) if scale < 1 else frame.copy()
    ih, iw = img.shape[:2]

    if zone_monitor is not None and zone_monitor.active:
        _draw_zones(img, zone_monitor)
    if (zone_monitor is not None and zone_monitor.active) or vest_monitor is not None:
        _draw_persons(img, persons or [], zone_monitor, vest_monitor)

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


def load_vest_model(vc: VestConfig, camera_id: int) -> tuple[YOLO, list[int]] | None:
    """Yelek modelini yükler. Yüklenemezse uyarı yazar ve None döner: kamera yeleksiz
    (yalnızca diğer kontrollerle) çalışmaya devam eder, dedektör çökmez.

    Yapılandırmadan gelen seçimde boş `vest.weights` zaten başlangıçta hata verir; bu koruma
    seçim backend'den geldiğinde ya da dosya yoksa / bozuksa içindir.
    """
    def skip(reason: str) -> None:
        log.warning("Kamera %s: yelek kontrolü atlandı (%s); diğer kontroller çalışıyor.",
                    camera_id, reason)

    if not vc.weights:
        skip("vest.weights boş")
        return None
    if vc.weights.endswith(".pt") and not Path(vc.weights).is_file():
        skip(f"model dosyası yok: {vc.weights}")
        return None
    try:
        model = YOLO(vc.weights)
    except Exception as exc:  # bozuk dosya, uyumsuz sürüm...
        skip(f"model yüklenemedi: {exc}")
        return None
    cls = [k for k, n in model.names.items() if n == vc.vest_class]
    if not cls:
        skip(f"modelde '{vc.vest_class}' sınıfı yok, sınıflar: {sorted(model.names.values())}")
        return None
    return model, cls


class CameraWorker(threading.Thread):
    def __init__(self, cam: CameraConfig, cfg: AppConfig, sink: _QueuedSink,
                 stop_event: threading.Event, show: bool = False,
                 zone_source: ZoneSource | None = None):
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
        # kendi model nesnesi olmalı. Baret kontrolü kapalı kamerada baret modeli yüklenmez.
        self.helmet_on = "helmet" in cam.checks
        self.model = YOLO(cfg.model.weights) if self.helmet_on else None
        if self.model is not None:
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

        # Yasaklı bölge: kişi modeli yalnızca bu kamerada yasaklı bölge varken yüklenir
        # ve çalışır; bölgesi olmayan kamera hız kaybetmez.
        self.zone_source = zone_source
        self._zones_version = -1
        self.zone_monitor = ZoneMonitor(
            window_frames=v.window_frames, min_hits=v.min_hits,
            forget_after_s=v.forget_after_s, dedup_s=v.dedup_s, dedup_radius=v.dedup_radius,
        )
        self.person_model: YOLO | None = None
        self._person_tick = 0
        self._persons: list[Detection] = []

        # Yelek: kişi modeli + yelek modeli; kişinin gövdesinde yelek kutusu yoksa ihlal.
        self.vest_model: YOLO | None = None
        self.vest_monitor: VestMonitor | None = None
        if "vest" in cam.checks:
            self._enable_vest()

        # Kontroller başta yapılandırmadan gelir; backend bölge kaynağı kamera için `checks`
        # gönderirse (panelde Baret / Yelek seçimi) çalışırken ona geçilir (`_sync_zones`).
        self._checks: tuple[str, ...] = tuple(c for c in ("helmet", "vest") if c in cam.checks)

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

                detections = self._process(frame) if self.helmet_on else []
                persons = self._process_persons(frame)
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
                        persons=persons, zone_monitor=self.zone_monitor,
                        vest_monitor=self.vest_monitor,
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
                     self.violations.suppressed
                     + (self.vest_monitor.suppressed if self.vest_monitor else 0))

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
            event = ViolationEvent(
                camera_id=self.cam.camera_id,
                type=v.type,
                confidence=v.confidence,
                bbox=list(v.bbox),
                track_id=v.track_id,
                model_version=m.version,
            )
            self._emit(frame, event)
        return detections

    # ------------------------------------------------------------ yasaklı bölge

    def _sync_zones(self) -> None:
        src = self.zone_source
        if src is None or src.version == self._zones_version:
            return
        self._zones_version = src.version
        self.zone_monitor.set_zones(src.zones_for(self.cam.camera_id))
        if self.zone_monitor.active:
            self._load_person_model(f"{len(self.zone_monitor.zones)} yasaklı bölge")
        checks = src.checks_for(self.cam.camera_id)
        if checks and checks != self._checks:
            self.apply_checks(checks)

    def apply_checks(self, checks: tuple[str, ...]) -> None:
        """Baret / yelek kontrolünü çalışırken açar ya da kapatır. Gereken model ilk açılışta
        yüklenir, kapatınca bellekte kalır (tekrar açmak hızlı olsun diye)."""
        log.info("Kamera %s: kontroller %s -> %s", self.cam.camera_id,
                 "+".join(self._checks) or "-", "+".join(checks))
        want_helmet = "helmet" in checks
        if want_helmet and self.model is None:
            self.model = YOLO(self.cfg.model.weights)
            self._check_classes()
        self.helmet_on = want_helmet
        if "vest" in checks:
            if self.vest_monitor is None:
                self._enable_vest()
        else:
            self.vest_monitor = None
        self._checks = checks

    def _enable_vest(self) -> None:
        """Yelek kontrolünü açar. Model yüklenemezse uyarı yazılır, kamera yeleksiz sürer."""
        if self.vest_model is None:
            loaded = load_vest_model(self.cfg.vest, self.cam.camera_id)
            if loaded is None:
                return
            self.vest_model, self._vest_cls = loaded
        v = self.cfg.violation
        self.vest_monitor = VestMonitor(
            window_frames=v.window_frames, min_hits=v.min_hits,
            forget_after_s=v.forget_after_s, dedup_s=v.dedup_s,
            dedup_radius=v.dedup_radius, min_person_height=self.cfg.vest.min_person_height,
        )
        self._load_person_model("yelek kontrolü")

    def _load_person_model(self, reason: str) -> None:
        if self.person_model is None:
            log.info("Kamera %s: %s, kişi modeli yükleniyor (%s)", self.cam.camera_id, reason,
                     self.cfg.zones.person_weights)
            self.person_model = YOLO(self.cfg.zones.person_weights)

    def _emit(self, frame: np.ndarray, event: ViolationEvent) -> None:
        snap = None
        if self.cfg.snapshot.enabled:
            snap = encode_snapshot(frame, self.cfg.snapshot.max_width,
                                   self.cfg.snapshot.jpeg_quality)
        self.sink.submit(event, snap)
        self.events_sent += 1

    def _process_persons(self, frame: np.ndarray) -> list[Detection]:
        """Kişileri bulur (yasaklı bölge ya da yelek kontrolü varsa); bölge ve yelek
        ihlallerini olaya çevirir. İkisi de yoksa kişi modeli hiç çalışmaz."""
        self._sync_zones()
        zones_on = self.zone_monitor.active
        if not (zones_on or self.vest_monitor) or self.person_model is None:
            self._persons = []
            return []
        m, z = self.cfg.model, self.cfg.zones
        # Kişiler kafa kutusu kadar hızlı değişmez: her N karede bir bakmak yeterli.
        # Aradaki karelerde son kutular çizilir, ihlal sayacı ilerlemez.
        self._person_tick += 1
        if (self._person_tick - 1) % z.person_stride:
            return self._persons
        result = self.person_model.track(
            frame, persist=True, tracker=m.tracker, imgsz=z.person_imgsz,
            conf=z.person_conf, iou=m.iou, device=m.device, classes=[_COCO_PERSON],
            verbose=False,
        )[0]

        persons = []
        boxes = result.boxes
        if boxes is not None and len(boxes):
            ids = boxes.id.int().tolist() if boxes.id is not None else [None] * len(boxes)
            for tid, conf, xyxyn in zip(ids, boxes.conf.tolist(), boxes.xyxyn.tolist()):
                persons.append(Detection(
                    track_id=tid, class_name="person", confidence=float(conf),
                    bbox=tuple(min(max(v, 0.0), 1.0) for v in xyxyn),
                ))

        now = time.monotonic()
        for zone, v in (self.zone_monitor.update(persons, now) if zones_on else []):
            event = ViolationEvent(
                camera_id=self.cam.camera_id,
                type=ZONE_EVENT_TYPE,
                confidence=v.confidence,
                bbox=list(v.bbox),
                track_id=v.track_id,
                model_version=f"{m.version}+{Path(z.person_weights).stem}",
                zone_id=zone.id,
            )
            log.info("Kamera %s: kişi #%s yasaklı bölgede (%s)", self.cam.camera_id,
                     v.track_id, zone.name)
            self._emit(frame, event)

        if self.vest_monitor is not None:
            self._process_vest(frame, persons, now)
        self._persons = persons
        return persons

    def _process_vest(self, frame: np.ndarray, persons: list[Detection], now: float) -> None:
        m, vc = self.cfg.model, self.cfg.vest
        result = self.vest_model.predict(
            frame, imgsz=vc.imgsz, conf=vc.conf, iou=m.iou, device=m.device,
            classes=self._vest_cls, verbose=False,
        )[0]
        vests = []
        boxes = result.boxes
        if boxes is not None and len(boxes):
            for conf, xyxyn in zip(boxes.conf.tolist(), boxes.xyxyn.tolist()):
                vests.append(Detection(None, vc.vest_class, float(conf),
                                       tuple(min(max(v, 0.0), 1.0) for v in xyxyn)))
        for v in self.vest_monitor.update(persons, vests, now):
            event = ViolationEvent(
                camera_id=self.cam.camera_id,
                type=VEST_EVENT_TYPE,
                confidence=v.confidence,
                bbox=list(v.bbox),
                track_id=v.track_id,
                model_version=f"{vc.version}+{Path(self.cfg.zones.person_weights).stem}",
            )
            log.info("Kamera %s: kişi #%s yeleksiz", self.cam.camera_id, v.track_id)
            self._emit(frame, event)
