"""Yelek ihlali: kişinin gövdesinde yelek kutusu yoksa olay.

- Kişiler hazır COCO modelinden (yasaklı bölgeyle aynı kişi modeli), yelek kutuları
  ayrı yelek modelinden gelir. Yelek modelinin "no_vest" sınıfına güvenilmez (testte
  zayıf); karar "bu kişinin gövdesinde yelek kutusu var mı?" sorusuyla verilir.
- Yelek kutusu kişiye aitse: kutunun büyük kısmı kişi kutusunun içinde ve merkezi
  kişinin gövde bandında (kafa ile diz arası).
- Çok küçük (uzaktaki) ya da kenardan kesilmiş kişiler için karar verilmez; bu
  karelerde sayaç ilerlemez.
- Baret ihlalindeki kuralın aynısı uygulanır (`ViolationTracker`): kişi son
  `window_frames` görünümünün en az `min_hits` tanesinde yeleksizse ihlal kesinleşir,
  o kişi için bir kez raporlanır.

Modelden ve kameradan bağımsızdır, tek başına test edilebilir.
"""

from __future__ import annotations

from .violation import BBox, ConfirmedViolation, Detection, ViolationTracker

EVENT_TYPE = "no_vest"           # backend EventType.no_vest
_NO_VEST = "no_vest_person"      # ViolationTracker'a verilen sahte sınıf adları
_VEST = "vest_person"
_UNKNOWN = "unknown"

# Gövde bandı: kişi kutusunun yüksekliğine göre (üstten). Kafa ve bacaklar dışarıda.
TORSO_TOP, TORSO_BOTTOM = 0.12, 0.75


def _intersection(a: BBox, b: BBox) -> float:
    iw = min(a[2], b[2]) - max(a[0], b[0])
    ih = min(a[3], b[3]) - max(a[1], b[1])
    return iw * ih if iw > 0 and ih > 0 else 0.0


def _area(b: BBox) -> float:
    return max(b[2] - b[0], 0.0) * max(b[3] - b[1], 0.0)


def vest_belongs_to(vest: BBox, person: BBox, min_inside: float = 0.5) -> bool:
    """Yelek kutusu bu kişinin gövdesinde mi?"""
    va = _area(vest)
    if va <= 0 or _intersection(vest, person) / va < min_inside:
        return False
    cx, cy = (vest[0] + vest[2]) / 2, (vest[1] + vest[3]) / 2
    ph = person[3] - person[1]
    top, bottom = person[1] + TORSO_TOP * ph, person[1] + TORSO_BOTTOM * ph
    return person[0] <= cx <= person[2] and top <= cy <= bottom


def judgeable(person: BBox, min_height: float, edge: float = 0.01) -> bool:
    """Bu kişi için yelek kararı verilebilir mi?

    Uzaktaki küçük kişide yelek modeli güvenilmez. Kutusu karenin üst ya da alt
    kenarına dayanan kişinin gövdesi kısmen dışarıda olabilir.
    """
    h = person[3] - person[1]
    return h >= min_height and person[1] > edge and person[3] < 1 - edge


def classify(persons: list[Detection], vests: list[Detection], min_height: float
             ) -> list[tuple[Detection, str]]:
    """Her kişi için: yelekli / yeleksiz / karar yok."""
    out = []
    for p in persons:
        if not judgeable(p.bbox, min_height):
            out.append((p, _UNKNOWN))
        elif any(vest_belongs_to(v.bbox, p.bbox) for v in vests):
            out.append((p, _VEST))
        else:
            out.append((p, _NO_VEST))
    return out


class VestMonitor:
    """Bir kameradaki kişilerin yelek durumunu izler."""

    def __init__(self, window_frames: int = 15, min_hits: int = 10,
                 forget_after_s: float = 5.0, dedup_s: float = 30.0,
                 dedup_radius: float = 1.5, min_person_height: float = 0.12):
        self.min_hits = min_hits
        self.min_person_height = min_person_height
        self._tracker = ViolationTracker({_NO_VEST: EVENT_TYPE}, window_frames=window_frames,
                                         min_hits=min_hits, forget_after_s=forget_after_s,
                                         dedup_s=dedup_s, dedup_radius=dedup_radius)
        self._last: dict[int, str] = {}      # track_id -> son karar (çizim için)

    @property
    def suppressed(self) -> int:
        return self._tracker.suppressed

    def update(self, persons: list[Detection], vests: list[Detection], now: float
               ) -> list[ConfirmedViolation]:
        """Bir karenin kişi ve yelek tespitlerini işler, yeni kesinleşen ihlalleri döndürür.

        Karar verilemeyen kişiler bu karede sayılmaz (geçmişleri bozulmaz).
        """
        judged = classify(persons, vests, self.min_person_height)
        self._last = {p.track_id: s for p, s in judged if p.track_id is not None}
        dets = [Detection(p.track_id, s, p.confidence, p.bbox)
                for p, s in judged if s != _UNKNOWN]
        return self._tracker.update(dets, now)

    def status(self, track_id: int | None) -> tuple[bool | None, bool, int]:
        """Ekranda göstermek için: (yelekli mi — karar yoksa None, kesinleşti mi, sayaç)."""
        reported, hits = self._tracker.track_status(track_id, EVENT_TYPE)
        state = self._last.get(track_id) if track_id is not None else None
        has_vest = None if state in (None, _UNKNOWN) else state == _VEST
        return has_vest, reported, hits
