"""İhlal mantığı: tek tek karelerdeki tespitleri kesinleşmiş olaylara çevirir.

Modelden ve kameradan bağımsızdır, bu yüzden tek başına test edilebilir.

Kural: Aynı track son `window_frames` görünümünün en az `min_hits` tanesinde
ihlal sınıfıyla görüldüyse ihlal kesinleşir ve o track + tür için
yalnızca BİR kez olay üretilir. Kısa süreli yanlış tespitler (1-2 kare)
böylece olay üretmez.

Kimlik değişimi koruması: Işık, buhar veya bir şeyin arkasında kalma yüzünden
tracker kişiyi kaybedip ona yeni bir track_id verebilir. Yeni track, son
`dedup_s` saniye içinde raporlanmış ve ŞU AN GÖRÜNMEYEN bir kişinin yerinde
(kutu boyutunun `dedup_radius` katı mesafede) ihlal verirse aynı kişi sayılır
ve tekrar olay üretilmez. Hâlâ görünen bir kişinin yanındaki ikinci kişi
ayrı kişi olduğu için normal şekilde raporlanır.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

BBox = tuple[float, float, float, float]


@dataclass(frozen=True)
class Detection:
    track_id: int | None
    class_name: str
    confidence: float
    bbox: BBox  # x1, y1, x2, y2 (0-1 arası)


@dataclass(frozen=True)
class ConfirmedViolation:
    track_id: int
    type: str                                # backend olay türü, ör. "no_helmet"
    confidence: float                        # penceredeki ihlal tespitlerinin ortalaması
    bbox: BBox                               # son görülen kutu


@dataclass
class _Reported:
    """Raporlanmış bir ihlalin son bilinen yeri (kimlik değişimine karşı)."""
    type: str
    bbox: BBox
    last_seen: float


@dataclass
class _TrackState:
    history: deque                           # (olay_türü | None, güven)
    last_seen: float
    last_bbox: BBox
    reported: dict = field(default_factory=dict)   # olay türü -> _Reported


def _overlap_of_smaller(a: BBox, b: BBox) -> float:
    """Kesişim alanı / küçük kutunun alanı. İç içe kutularda 1'e yakındır."""
    iw = min(a[2], b[2]) - max(a[0], b[0])
    ih = min(a[3], b[3]) - max(a[1], b[1])
    if iw <= 0 or ih <= 0:
        return 0.0
    smaller = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return iw * ih / smaller if smaller > 0 else 0.0


def _is_near(a: BBox, b: BBox, radius: float) -> bool:
    """İki kutunun merkezleri, b'nin boyutunun `radius` katından yakın mı?"""
    acx, acy = (a[0] + a[2]) / 2, (a[1] + a[3]) / 2
    bcx, bcy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    size = max(b[2] - b[0], b[3] - b[1], 1e-6)
    return ((acx - bcx) ** 2 + (acy - bcy) ** 2) ** 0.5 <= radius * size


class ViolationTracker:
    def __init__(
        self,
        violation_classes: dict[str, str],
        window_frames: int = 15,
        min_hits: int = 10,
        forget_after_s: float = 5.0,
        dedup_s: float = 30.0,
        dedup_radius: float = 1.5,
    ):
        self.violation_classes = violation_classes
        self.window_frames = window_frames
        self.min_hits = min_hits
        self.forget_after_s = forget_after_s
        self.dedup_s = dedup_s
        self.dedup_radius = dedup_radius
        self.overlap_same = 0.6              # iç içe kutu eşiği (küçük kutunun oranı)
        self._tracks: dict[int, _TrackState] = {}
        self._recent: list[_Reported] = []
        self.suppressed = 0                  # kimlik değişimi yüzünden engellenen olay sayısı

    @property
    def active_tracks(self) -> int:
        return len(self._tracks)

    def update(self, detections: list[Detection], now: float) -> list[ConfirmedViolation]:
        """Bir karenin tespitlerini işler, yeni kesinleşen ihlalleri döndürür.

        `now` monoton bir saat olmalı (time.monotonic()); görünmeyen
        track'leri unutmak ve kimlik değişimini anlamak için kullanılır.
        """
        # 1) Geçmişleri güncelle. Raporlanmış kişilerin son yerini de tazele;
        #    böylece 2. adımda "şu an görünen" kişiler ayırt edilebilir.
        seen: list[tuple[Detection, _TrackState, str | None]] = []
        for det in detections:
            if det.track_id is None:
                # Tracker henüz kimlik atamadıysa karar veremeyiz.
                continue

            state = self._tracks.get(det.track_id)
            if state is None:
                state = _TrackState(
                    history=deque(maxlen=self.window_frames),
                    last_seen=now,
                    last_bbox=det.bbox,
                )
                self._tracks[det.track_id] = state

            event_type = self.violation_classes.get(det.class_name)
            state.history.append((event_type, det.confidence))
            state.last_seen = now
            state.last_bbox = det.bbox
            for rep in state.reported.values():
                rep.bbox, rep.last_seen = det.bbox, now
            seen.append((det, state, event_type))

        # 2) Yeni kesinleşen ihlaller.
        confirmed: list[ConfirmedViolation] = []
        for det, state, event_type in seen:
            if event_type is None or event_type in state.reported:
                continue

            hits = [c for t, c in state.history if t == event_type]
            if len(hits) < self.min_hits:
                continue

            previous = self._find_lost(event_type, det.bbox, now)
            if previous is not None:
                # Aynı kişi, yeni track_id ile geri geldi: olay üretme,
                # ama bu track'i o kayda bağla.
                previous.bbox, previous.last_seen = det.bbox, now
                state.reported[event_type] = previous
                self.suppressed += 1
                continue

            rep = _Reported(type=event_type, bbox=det.bbox, last_seen=now)
            self._recent.append(rep)
            state.reported[event_type] = rep
            confirmed.append(
                ConfirmedViolation(
                    track_id=det.track_id,
                    type=event_type,
                    confidence=round(sum(hits) / len(hits), 4),
                    bbox=det.bbox,
                )
            )

        self._forget_stale(now)
        return confirmed

    def track_status(self, track_id: int | None, event_type: str) -> tuple[bool, int]:
        """Ekranda göstermek için: (ihlal kesinleşti mi, penceredeki ihlal sayısı)."""
        state = self._tracks.get(track_id) if track_id is not None else None
        if state is None:
            return False, 0
        hits = sum(1 for t, _ in state.history if t == event_type)
        return event_type in state.reported, hits

    def _find_lost(self, event_type: str, bbox: BBox, now: float) -> _Reported | None:
        """Bu ihlal, zaten raporlanmış bir kişiye mi ait?

        - Sahibi görünmüyorsa: yakınlardaysa aynı kişi (kimlik değişimi).
        - Sahibi görünüyorsa: kutular iç içeyse aynı kişi. Model bazen aynı kafaya
          iç içe iki kutu çizer ve tracker ikisine ayrı numara verir. Yan yana duran
          iki farklı kişinin kutuları bu kadar örtüşmez.
        """
        for rep in self._recent:
            if rep.type != event_type or now - rep.last_seen > self.dedup_s:
                continue
            if rep.last_seen < now:                   # sahibi bu karede görünmüyor
                if _is_near(bbox, rep.bbox, self.dedup_radius):
                    return rep
            elif _overlap_of_smaller(bbox, rep.bbox) >= self.overlap_same:
                return rep
        return None

    def _forget_stale(self, now: float) -> None:
        stale = [
            tid for tid, s in self._tracks.items()
            if now - s.last_seen > self.forget_after_s
        ]
        for tid in stale:
            del self._tracks[tid]
        self._recent = [r for r in self._recent if now - r.last_seen <= self.dedup_s]
