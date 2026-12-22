from pathlib import Path

import pytest

from baret_detector.config import VestConfig, load_config
from baret_detector.pipeline import load_vest_model
from baret_detector.vest import VestMonitor, classify, judgeable, vest_belongs_to
from baret_detector.violation import Detection

PERSON = (0.40, 0.20, 0.60, 0.80)        # yükseklik 0.6
TORSO_VEST = (0.42, 0.32, 0.58, 0.55)    # gövdede


def person(tid, box=PERSON, conf=0.9):
    return Detection(tid, "person", conf, box)


def vest(box=TORSO_VEST, conf=0.8):
    return Detection(None, "vest", conf, box)


def shift(box, dx):
    return (box[0] + dx, box[1], box[2] + dx, box[3])


def run(m, frames):
    """frames: [(kişiler, yelekler), ...] -> tüm olaylar."""
    return [e for t, (ps, vs) in enumerate(frames) for e in m.update(ps, vs, float(t))]


# ------------------------------------------------------------------ geometri

def test_vest_on_torso_belongs_to_person():
    assert vest_belongs_to(TORSO_VEST, PERSON)


def test_vest_of_neighbour_does_not_count():
    assert not vest_belongs_to(shift(TORSO_VEST, 0.3), PERSON)


def test_vest_only_touching_edge_does_not_count():
    # Yanındaki kişinin yeleği bu kişinin kutusuna biraz taşıyor.
    assert not vest_belongs_to((0.55, 0.32, 0.75, 0.55), PERSON)


def test_box_at_head_or_feet_is_not_a_vest_on_torso():
    assert not vest_belongs_to((0.45, 0.20, 0.55, 0.26), PERSON)   # kafa
    assert not vest_belongs_to((0.42, 0.72, 0.58, 0.80), PERSON)   # ayaklar


def test_small_or_cut_person_not_judged():
    assert judgeable(PERSON, 0.12)
    assert not judgeable((0.4, 0.5, 0.45, 0.58), 0.12)             # uzakta, küçük
    assert not judgeable((0.4, 0.0, 0.6, 0.6), 0.12)               # üst kenardan kesik
    assert not judgeable((0.4, 0.5, 0.6, 1.0), 0.12)               # alt kenardan kesik


def test_classify_two_people_one_vest():
    a, b = person(1), person(2, shift(PERSON, 0.3))
    states = dict((p.track_id, s) for p, s in classify([a, b], [vest()], 0.12))
    assert states == {1: "vest_person", 2: "no_vest_person"}


# ------------------------------------------------------------------ kural

def test_no_vest_confirmed_once_after_min_hits():
    m = VestMonitor(window_frames=5, min_hits=3)
    events = run(m, [([person(1)], [])] * 10)
    assert len(events) == 1
    assert events[0].type == "no_vest" and events[0].track_id == 1
    assert events[0].bbox == PERSON


def test_person_with_vest_never_reported():
    m = VestMonitor(window_frames=5, min_hits=3)
    assert run(m, [([person(1)], [vest()])] * 10) == []


def test_vest_missed_in_few_frames_does_not_trigger():
    # Yelek modeli 5 karenin 2'sinde yeleği kaçırıyor: kural 3/5 olduğu için olay yok.
    m = VestMonitor(window_frames=5, min_hits=3)
    frames = [([person(1)], [] if t % 5 in (1, 3) else [vest()]) for t in range(20)]
    assert run(m, frames) == []


def test_unjudgeable_frames_do_not_count():
    # Kişi uzaktayken (küçük) yeleksiz görünse de sayılmaz.
    m = VestMonitor(window_frames=5, min_hits=3, min_person_height=0.12)
    far = person(1, (0.4, 0.5, 0.45, 0.58))
    assert run(m, [([far], [])] * 10) == []


def test_two_people_only_unvested_reported():
    m = VestMonitor(window_frames=5, min_hits=3)
    a, b = person(1), person(2, shift(PERSON, 0.3))
    events = run(m, [([a, b], [vest()])] * 6)
    assert [e.track_id for e in events] == [2]


def test_id_switch_not_reported_twice():
    m = VestMonitor(window_frames=5, min_hits=3, dedup_s=30)
    first = run(m, [([person(1)], [])] * 4)
    gap = run(m, [([], [])] * 2)
    second = run(m, [([person(9)], [])] * 4)
    assert len(first) == 1 and gap == [] and second == []
    assert m.suppressed == 1


def test_status_for_drawing():
    m = VestMonitor(window_frames=5, min_hits=3)
    m.update([person(1), person(2, shift(PERSON, 0.3))], [vest()], 0.0)
    assert m.status(1) == (True, False, 0)
    assert m.status(2) == (False, False, 1)
    assert m.status(77) == (None, False, 0)


# ------------------------------------------------------------------ yapılandırma

BASE = "model: {weights: w.pt, version: v1}\n"


def write(tmp_path: Path, text: str) -> Path:
    p = tmp_path / "c.yaml"
    p.write_text(BASE + text, encoding="utf-8")
    return p


def test_checks_default_helmet(tmp_path: Path):
    cfg = load_config(write(tmp_path, "cameras: [{camera_id: 1, source: '0'}]\n"))
    assert cfg.cameras[0].checks == ["helmet"]
    assert cfg.vest.weights is None


def test_vest_check_needs_weights(tmp_path: Path):
    p = write(tmp_path, "cameras: [{camera_id: 1, source: '0', checks: [helmet, vest]}]\n")
    with pytest.raises(ValueError, match="vest.weights"):
        load_config(p)


def test_vest_check_with_weights(tmp_path: Path):
    cfg = load_config(write(tmp_path,
                            "cameras: [{camera_id: 1, source: '0', checks: [vest]}]\n"
                            "vest: {weights: v.pt, min_person_height: 0.2}\n"))
    assert cfg.cameras[0].checks == ["vest"]
    assert cfg.vest.weights == "v.pt" and cfg.vest.min_person_height == 0.2


@pytest.mark.parametrize("checks", ["[gloves]", "[]"])
def test_bad_checks_rejected(tmp_path: Path, checks: str):
    p = write(tmp_path, f"cameras: [{{camera_id: 1, source: '0', checks: {checks}}}]\n")
    with pytest.raises(ValueError, match="Kamera 1"):
        load_config(p)


# ------------------------------------------------------------------ yükleme

def test_missing_vest_weights_skip_with_warning(tmp_path: Path, caplog):
    assert load_vest_model(VestConfig(weights=None), 2) is None
    assert load_vest_model(VestConfig(weights=str(tmp_path / "yok.pt")), 2) is None
    assert "yelek kontrolü atlandı" in caplog.text


def test_broken_vest_weights_skip_with_warning(tmp_path: Path, caplog):
    bad = tmp_path / "bozuk.pt"
    bad.write_bytes(b"bu bir model degil")
    assert load_vest_model(VestConfig(weights=str(bad)), 3) is None
    assert "model yüklenemedi" in caplog.text


# ------------------------------------------------------------------ kontrolleri çalışırken değiştirme

class _FakeYOLO:
    def __init__(self, weights):
        self.weights = weights
        self.names = {0: "helmet", 1: "no_helmet"}


def _bare_worker(monkeypatch, checks, vest_weights="vest.pt"):
    """Modelleri yüklemeden, yalnızca apply_checks'in kullandığı alanlarla bir CameraWorker."""
    from types import SimpleNamespace

    from baret_detector import pipeline
    from baret_detector.config import ViolationConfig

    monkeypatch.setattr(pipeline, "YOLO", _FakeYOLO)
    w = pipeline.CameraWorker.__new__(pipeline.CameraWorker)
    w.cam = SimpleNamespace(camera_id=2, checks=list(checks))
    w.cfg = SimpleNamespace(
        model=SimpleNamespace(weights="best.pt", violation_classes={"no_helmet": "no_helmet"}),
        vest=VestConfig(weights=vest_weights),
        violation=ViolationConfig(),
        zones=SimpleNamespace(person_weights="yolo11s.pt"),
    )
    w.helmet_on = "helmet" in checks
    w.model = _FakeYOLO("best.pt") if w.helmet_on else None
    w.vest_model = w.vest_monitor = w.person_model = None
    w._checks = tuple(checks)
    return w, pipeline


def test_apply_checks_turns_vest_on_and_off(monkeypatch):
    w, pipeline = _bare_worker(monkeypatch, ["helmet"])
    monkeypatch.setattr(pipeline, "load_vest_model", lambda vc, cam: (_FakeYOLO(vc.weights), [0]))
    w.apply_checks(("helmet", "vest"))
    assert w.helmet_on and w.vest_monitor is not None and w.person_model is not None
    w.apply_checks(("helmet",))
    assert w.vest_monitor is None and w.vest_model is not None     # model bellekte kalır
    w.apply_checks(("vest",))
    assert not w.helmet_on and w.vest_monitor is not None


def test_apply_checks_loads_helmet_model_when_enabled(monkeypatch):
    w, _ = _bare_worker(monkeypatch, ["vest"], vest_weights=None)
    w.apply_checks(("helmet",))
    assert w.helmet_on and w.model.weights == "best.pt"


def test_apply_checks_vest_model_missing_keeps_running(monkeypatch):
    w, _ = _bare_worker(monkeypatch, ["helmet"], vest_weights=None)   # vest.weights boş
    w.apply_checks(("helmet", "vest"))
    assert w.helmet_on and w.vest_monitor is None
    assert w._checks == ("helmet", "vest")      # aynı seçim için tekrar denenmez
