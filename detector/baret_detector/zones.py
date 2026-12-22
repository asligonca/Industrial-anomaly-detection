"""Yasaklı bölge ihlali: kişinin ayak noktası yasaklı bir bölgenin içindeyse olay.

- Bölgeler backend'den (`GET /api/internal/cameras` cevabındaki `zones`) ya da
  yapılandırma dosyasından gelir. Backend kaynağında aynı cevaptaki kamera başına
  `checks` (baret / yelek seçimi) de buradan okunur. Köşeler kareye göre 0–1 arasıdır, (0, 0) sol üst.
- Kişinin yeri kutunun alt orta noktasıdır (ayaklar): kafanın değil, basılan yerin
  bölgede olması önemlidir.
- Her bölge için baret ihlalindeki kuralın aynısı uygulanır (`ViolationTracker`):
  kişi son `window_frames` görünümünün en az `min_hits` tanesinde bölgedeyse ihlal
  kesinleşir, o kişi o bölge için bir kez raporlanır. Bölge sınırında bir anlık
  geçişler ve kimlik değişimleri böylece olay üretmez.

Modelden ve kameradan bağımsızdır, tek başına test edilebilir.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass

import requests

from .violation import BBox, ConfirmedViolation, Detection, ViolationTracker

log = logging.getLogger(__name__)

RESTRICTED = "restricted"            # backend ZoneRuleType.restricted
EVENT_TYPE = "restricted_zone"       # backend EventType.restricted_zone
_INSIDE = "inside"                   # ViolationTracker'a verilen sahte sınıf adı
CHECKS = ("helmet", "vest")          # backend CameraCheck değerleri

Point = tuple[float, float]


@dataclass(frozen=True)
class Zone:
    id: int
    camera_id: int
    name: str
    polygon: tuple[Point, ...]
    rule_type: str = RESTRICTED

    @classmethod
    def from_dict(cls, d: dict, camera_id: int | None = None) -> "Zone":
        polygon = tuple((float(p[0]), float(p[1])) for p in d["polygon"])
        if len(polygon) < 3:
            raise ValueError(f"Bölge {d.get('id')}: en az 3 köşe gerekli")
        return cls(
            id=int(d["id"]),
            camera_id=int(d.get("camera_id", camera_id)),
            name=str(d.get("name") or f"Bölge {d['id']}"),
            polygon=polygon,
            rule_type=str(d.get("rule_type", RESTRICTED)),
        )


def point_in_polygon(x: float, y: float, polygon: tuple[Point, ...]) -> bool:
    """Ray casting. Kenarın tam üstündeki nokta için sonuç iki yana da düşebilir."""
    inside = False
    n = len(polygon)
    for i in range(n):
        x1, y1 = polygon[i]
        x2, y2 = polygon[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            cross_x = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if x < cross_x:
                inside = not inside
    return inside


def foot_point(bbox: BBox) -> Point:
    """Kişi kutusunun alt orta noktası."""
    return (bbox[0] + bbox[2]) / 2, bbox[3]


class ZoneMonitor:
    """Bir kameranın yasaklı bölgelerini izler (bölge başına bir ViolationTracker)."""

    def __init__(self, window_frames: int = 15, min_hits: int = 10,
                 forget_after_s: float = 5.0, dedup_s: float = 30.0,
                 dedup_radius: float = 1.5):
        self._params = dict(window_frames=window_frames, min_hits=min_hits,
                            forget_after_s=forget_after_s, dedup_s=dedup_s,
                            dedup_radius=dedup_radius)
        self.min_hits = min_hits
        self.zones: list[Zone] = []
        self._trackers: dict[int, ViolationTracker] = {}

    def set_zones(self, zones: list[Zone]) -> None:
        """Bölge listesini günceller. Değişmeyen bölgelerin geçmişi korunur."""
        restricted = [z for z in zones if z.rule_type == RESTRICTED]
        self._trackers = {
            z.id: self._trackers.get(z.id) or ViolationTracker({_INSIDE: EVENT_TYPE},
                                                               **self._params)
            for z in restricted
        }
        self.zones = restricted

    @property
    def active(self) -> bool:
        return bool(self.zones)

    def update(self, persons: list[Detection], now: float
               ) -> list[tuple[Zone, ConfirmedViolation]]:
        """Bir karenin kişi tespitlerini işler, yeni kesinleşen bölge ihlallerini döndürür."""
        confirmed: list[tuple[Zone, ConfirmedViolation]] = []
        for zone in self.zones:
            dets = [
                Detection(p.track_id, _INSIDE if point_in_polygon(*foot_point(p.bbox),
                                                                   zone.polygon) else "outside",
                          p.confidence, p.bbox)
                for p in persons
            ]
            for v in self._trackers[zone.id].update(dets, now):
                confirmed.append((zone, v))
        return confirmed

    def status(self, track_id: int | None) -> tuple[Zone | None, bool, int]:
        """Ekranda göstermek için: (kişinin içinde olduğu en kötü bölge, kesinleşti mi, sayaç)."""
        best: tuple[Zone | None, bool, int] = (None, False, 0)
        for zone in self.zones:
            reported, hits = self._trackers[zone.id].track_status(track_id, EVENT_TYPE)
            if (reported, hits) > (best[1], best[2]):
                best = (zone, reported, hits)
        return best


# ---------------------------------------------------------------- bölge kaynağı

def parse_backend_cameras(payload: list[dict]) -> dict[int, list[Zone]]:
    """`GET /api/internal/cameras` cevabından kamera -> bölgeler.

    Kamerada `zones` alanı yoksa (backend henüz eklemediyse) o kameranın bölgesi yok sayılır.
    Hatalı bir bölge atlanır, diğerleri kullanılır.
    """
    result: dict[int, list[Zone]] = {}
    for cam in payload:
        cam_id = int(cam["id"])
        zones = []
        for z in cam.get("zones") or []:
            try:
                zones.append(Zone.from_dict(z, camera_id=cam_id))
            except (KeyError, TypeError, ValueError) as exc:
                log.warning("Kamera %s: hatalı bölge atlandı (%s)", cam_id, exc)
        result[cam_id] = zones
    return result


def parse_backend_checks(payload: list[dict]) -> dict[int, tuple[str, ...]]:
    """`GET /api/internal/cameras` cevabından kamera -> kontroller (`checks`).

    `checks` alanı olmayan kamera listeye girmez (dedektör yapılandırmadaki seçimle devam eder).
    Boş ya da bilinmeyen değer içeren seçim uyarıyla atlanır.
    """
    result: dict[int, tuple[str, ...]] = {}
    for cam in payload:
        checks = cam.get("checks")
        if checks is None:
            continue
        cam_id = int(cam["id"])
        if (not isinstance(checks, list) or not checks
                or any(c not in CHECKS for c in checks)):
            log.warning("Kamera %s: geçersiz checks atlandı (%r)", cam_id, checks)
            continue
        result[cam_id] = tuple(c for c in CHECKS if c in checks)
    return result


class ZoneSource:
    """Kameraların bölgelerini (ve backend kaynağında kontrollerini) tutar; backend
    kaynağında belirli aralıkla yeniler."""

    def __init__(self, static: list[Zone] | None = None, url: str | None = None,
                 api_key: str | None = None, refresh_s: float = 30.0,
                 timeout_s: float = 5.0):
        self._lock = threading.Lock()
        self._by_camera: dict[int, list[Zone]] = {}
        self._checks: dict[int, tuple[str, ...]] = {}
        self.version = 0                    # her değişiklikte artar (worker'lar buna bakar)
        self.url, self.api_key = url, api_key
        self.refresh_s, self.timeout_s = refresh_s, timeout_s
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        if static is not None:
            by_cam: dict[int, list[Zone]] = {}
            for z in static:
                by_cam.setdefault(z.camera_id, []).append(z)
            self._set(by_cam)

    def zones_for(self, camera_id: int) -> list[Zone]:
        with self._lock:
            return list(self._by_camera.get(camera_id, []))

    def checks_for(self, camera_id: int) -> tuple[str, ...] | None:
        """Backend'in bu kamera için seçtiği kontroller; seçim yoksa None."""
        with self._lock:
            return self._checks.get(camera_id)

    def _set(self, by_camera: dict[int, list[Zone]],
             checks: dict[int, tuple[str, ...]] | None = None) -> bool:
        checks = self._checks if checks is None else checks
        with self._lock:
            zones_changed = by_camera != self._by_camera
            checks_changed = checks != self._checks
            if not (zones_changed or checks_changed):
                return False
            self._by_camera, self._checks = by_camera, checks
            self.version += 1
        if checks_changed:
            log.info("Kamera kontrolleri güncellendi: %s",
                     ", ".join(f"{k}={'+'.join(v)}" for k, v in sorted(checks.items())))
        if not zones_changed:
            return True
        total = sum(len(v) for v in by_camera.values())
        restricted = sum(1 for v in by_camera.values() for z in v if z.rule_type == RESTRICTED)
        log.info("Bölgeler güncellendi: %d bölge, %d yasaklı", total, restricted)
        return True

    def refresh(self) -> bool:
        """Backend'den bir kez çeker. Hata olursa eldeki bölgeler korunur."""
        if not self.url:
            return False
        try:
            r = requests.get(self.url, headers={"X-API-Key": self.api_key or ""},
                             timeout=self.timeout_s)
            r.raise_for_status()
            payload = r.json()
            return self._set(parse_backend_cameras(payload), parse_backend_checks(payload))
        except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
            log.warning("Bölgeler alınamadı (%s), eldeki bölgelerle devam.", exc)
            return False

    def start(self) -> None:
        if not self.url:
            return
        self.refresh()
        self._thread = threading.Thread(target=self._run, name="zones", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.wait(self.refresh_s):
            self.refresh()

    def stop(self) -> None:
        self._stop.set()
