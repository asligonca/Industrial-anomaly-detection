from pathlib import Path

import pytest
import requests

from baret_detector import zones as zones_mod
from baret_detector.config import load_config
from baret_detector.violation import Detection
from baret_detector.zones import (
    Zone,
    ZoneMonitor,
    ZoneSource,
    foot_point,
    parse_backend_cameras,
    parse_backend_checks,
    point_in_polygon,
)

SQUARE = ((0.5, 0.5), (1.0, 0.5), (1.0, 1.0), (0.5, 1.0))   # sağ alt çeyrek


def zone(zid=7, cam=1, polygon=SQUARE, rule="restricted", name="Server odası"):
    return Zone(id=zid, camera_id=cam, name=name, polygon=polygon, rule_type=rule)


def person(tid, foot_x, foot_y, h=0.3, w=0.1, conf=0.9):
    """Ayak noktası (foot_x, foot_y) olan kişi kutusu."""
    return Detection(tid, "person", conf, (foot_x - w / 2, foot_y - h, foot_x + w / 2, foot_y))


# ------------------------------------------------------------------ geometri

def test_point_in_polygon_square():
    assert point_in_polygon(0.75, 0.75, SQUARE)
    assert not point_in_polygon(0.25, 0.75, SQUARE)
    assert not point_in_polygon(0.75, 0.25, SQUARE)


def test_point_in_polygon_concave():
    # L şekli: sol sütun + alt satır; sağ üst köşe dışarıda.
    l_shape = ((0, 0), (0.3, 0), (0.3, 0.7), (1, 0.7), (1, 1), (0, 1))
    assert point_in_polygon(0.1, 0.1, l_shape)
    assert point_in_polygon(0.9, 0.9, l_shape)
    assert not point_in_polygon(0.8, 0.3, l_shape)


def test_foot_point_is_bottom_center():
    assert foot_point((0.2, 0.1, 0.4, 0.9)) == pytest.approx((0.3, 0.9))


def test_head_inside_but_feet_outside_is_not_in_zone():
    # Kutu bölgeye uzanıyor ama ayaklar bölgenin üstünde (dışında).
    m = ZoneMonitor(window_frames=5, min_hits=3)
    m.set_zones([zone(polygon=((0, 0), (1, 0), (1, 0.4), (0, 0.4)))])  # üst şerit
    tall = Detection(1, "person", 0.9, (0.4, 0.1, 0.5, 0.8))           # ayaklar y=0.8
    events = [e for t in range(5) for e in m.update([tall], float(t))]
    assert events == []


# ------------------------------------------------------------------ kural

def test_confirms_after_min_hits_once():
    m = ZoneMonitor(window_frames=5, min_hits=3)
    m.set_zones([zone()])
    events = []
    for t in range(10):
        events += m.update([person(1, 0.75, 0.9)], float(t))
    assert len(events) == 1
    z, v = events[0]
    assert z.id == 7 and v.type == "restricted_zone" and v.track_id == 1


def test_brief_entry_does_not_trigger():
    m = ZoneMonitor(window_frames=5, min_hits=3)
    m.set_zones([zone()])
    path = [(0.3, 0.9), (0.3, 0.9), (0.6, 0.9), (0.6, 0.9), (0.3, 0.9), (0.3, 0.9)]
    events = [e for t, (x, y) in enumerate(path) for e in m.update([person(1, x, y)], float(t))]
    assert events == []


def test_person_outside_never_triggers():
    m = ZoneMonitor(window_frames=5, min_hits=3)
    m.set_zones([zone()])
    events = [e for t in range(20) for e in m.update([person(1, 0.2, 0.9)], float(t))]
    assert events == []


def test_two_people_in_zone_both_reported():
    m = ZoneMonitor(window_frames=5, min_hits=3)
    m.set_zones([zone()])
    events = []
    for t in range(5):
        events += m.update([person(1, 0.6, 0.9), person(2, 0.9, 0.9)], float(t))
    assert sorted(v.track_id for _, v in events) == [1, 2]


def test_each_zone_reported_separately():
    m = ZoneMonitor(window_frames=5, min_hits=3)
    left = zone(zid=1, polygon=((0, 0.5), (0.5, 0.5), (0.5, 1), (0, 1)), name="Sol")
    m.set_zones([left, zone(zid=2, name="Sağ")])
    events = []
    for t in range(5):
        events += m.update([person(1, 0.25, 0.9)], float(t))
    for t in range(5, 10):
        events += m.update([person(1, 0.75, 0.9)], float(t))
    assert [z.id for z, _ in events] == [1, 2]


def test_id_switch_in_zone_not_reported_twice():
    m = ZoneMonitor(window_frames=5, min_hits=3, dedup_s=30)
    m.set_zones([zone()])
    events = [e for t in range(5) for e in m.update([person(1, 0.75, 0.9)], float(t))]
    # Aynı yerde yeni track_id (tracker kişiyi kaybetti).
    events += [e for t in range(5, 12) for e in m.update([person(9, 0.76, 0.9)], float(t))]
    assert len(events) == 1


def test_non_restricted_zones_ignored():
    m = ZoneMonitor(window_frames=5, min_hits=3)
    m.set_zones([zone(rule="ppe_helmet")])
    assert not m.active
    assert [e for t in range(5) for e in m.update([person(1, 0.75, 0.9)], float(t))] == []


def test_set_zones_keeps_history_of_unchanged_zone():
    m = ZoneMonitor(window_frames=5, min_hits=3)
    m.set_zones([zone()])
    for t in range(2):
        m.update([person(1, 0.75, 0.9)], float(t))
    m.set_zones([zone(), zone(zid=8, polygon=((0, 0), (0.1, 0), (0.1, 0.1)))])
    events = m.update([person(1, 0.75, 0.9)], 2.0)      # 3. görünüm -> kesinleşir
    assert [z.id for z, _ in events] == [7]


def test_status_for_drawing():
    m = ZoneMonitor(window_frames=5, min_hits=3)
    m.set_zones([zone()])
    m.update([person(1, 0.75, 0.9), person(2, 0.2, 0.9)], 0.0)
    z, reported, hits = m.status(1)
    assert z.id == 7 and not reported and hits == 1
    assert m.status(2) == (None, False, 0)


# ------------------------------------------------------------------ kaynak

def test_parse_backend_cameras():
    payload = [
        {"id": 1, "name": "KAM-01", "zones": [
            {"id": 3, "name": "Kırmızı alan", "rule_type": "restricted",
             "polygon": [[0.5, 0.3], [0.9, 0.3], [0.9, 0.8]]},
            {"id": 4, "name": "bozuk", "rule_type": "restricted", "polygon": [[0, 0]]},
        ]},
        {"id": 2, "name": "KAM-02"},                # backend henüz zones göndermiyor
    ]
    result = parse_backend_cameras(payload)
    assert [z.id for z in result[1]] == [3]
    assert result[1][0].camera_id == 1 and result[1][0].polygon[0] == (0.5, 0.3)
    assert result[2] == []


def test_zone_source_static():
    src = ZoneSource(static=[zone(cam=1), zone(zid=8, cam=2)])
    assert [z.id for z in src.zones_for(1)] == [7]
    assert src.zones_for(3) == []
    assert src.version == 1


class _Resp:
    def __init__(self, data, status=200):
        self._data, self.status_code = data, status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))

    def json(self):
        return self._data


def test_zone_source_refresh_and_keep_on_error(monkeypatch):
    calls = []
    responses = [
        _Resp([{"id": 1, "zones": [{"id": 3, "polygon": [[0, 0], [1, 0], [1, 1]]}]}]),
        _Resp([{"id": 1, "zones": [{"id": 3, "polygon": [[0, 0], [1, 0], [1, 1]]}]}]),
        _Resp({}, status=503),
    ]

    def fake_get(url, headers, timeout):
        calls.append(headers["X-API-Key"])
        return responses.pop(0)

    monkeypatch.setattr(zones_mod.requests, "get", fake_get)
    src = ZoneSource(url="http://127.0.0.1:8000/api/internal/cameras", api_key="k")
    assert src.refresh() and src.version == 1
    assert not src.refresh() and src.version == 1        # değişmedi
    assert not src.refresh()                             # 503: eldekiler korunur
    assert [z.id for z in src.zones_for(1)] == [3]
    assert calls == ["k", "k", "k"]


def test_parse_backend_checks():
    payload = [
        {"id": 1, "checks": ["vest", "helmet"]},     # sıra sabitlenir
        {"id": 2, "checks": ["vest"]},
        {"id": 3},                                   # alan yok: yapılandırmadaki seçim kalır
        {"id": 4, "checks": []},                     # boş: atlanır
        {"id": 5, "checks": ["helmet", "gozluk"]},   # bilinmeyen: atlanır
    ]
    assert parse_backend_checks(payload) == {1: ("helmet", "vest"), 2: ("vest",)}


def test_zone_source_checks_change_bumps_version(monkeypatch):
    responses = [
        _Resp([{"id": 1, "zones": [], "checks": ["helmet"]}]),
        _Resp([{"id": 1, "zones": [], "checks": ["helmet", "vest"]}]),
        _Resp([{"id": 1, "zones": [], "checks": ["helmet", "vest"]}]),
    ]
    monkeypatch.setattr(zones_mod.requests, "get", lambda url, headers, timeout: responses.pop(0))
    src = ZoneSource(url="http://127.0.0.1:8000/api/internal/cameras", api_key="k")
    assert src.refresh() and src.checks_for(1) == ("helmet",)
    v = src.version
    assert src.refresh() and src.version == v + 1       # yalnızca checks değişti
    assert src.checks_for(1) == ("helmet", "vest")
    assert not src.refresh() and src.version == v + 1
    assert src.checks_for(2) is None


def test_zone_source_static_has_no_checks():
    assert ZoneSource(static=[zone(cam=1)]).checks_for(1) is None


# ------------------------------------------------------------------ yapılandırma

BASE = """
model: {weights: w.pt, version: v1}
cameras: [{camera_id: 1, source: "0"}]
sink: {type: http, url: "http://127.0.0.1:8000/api/internal/events", api_key: k}
"""


def test_config_derives_zone_url_from_sink(tmp_path: Path):
    p = tmp_path / "c.yaml"
    p.write_text(BASE + "zones: {enabled: true}\n", encoding="utf-8")
    cfg = load_config(p)
    assert cfg.zones.url == "http://127.0.0.1:8000/api/internal/cameras"


def test_config_zones_off_by_default(tmp_path: Path):
    p = tmp_path / "c.yaml"
    p.write_text(BASE, encoding="utf-8")
    assert load_config(p).zones.enabled is False


def test_config_backend_source_needs_url(tmp_path: Path):
    p = tmp_path / "c.yaml"
    p.write_text("model: {weights: w.pt, version: v1}\n"
                 "cameras: [{camera_id: 1, source: '0'}]\n"
                 "zones: {enabled: true}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="zones"):
        load_config(p)
