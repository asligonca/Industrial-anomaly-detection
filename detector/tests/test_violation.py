from baret_detector.violation import Detection, ViolationTracker

BOX = (0.1, 0.1, 0.2, 0.2)


def det(tid, cls, conf=0.9, bbox=BOX):
    return Detection(track_id=tid, class_name=cls, confidence=conf, bbox=bbox)


def make(**kw):
    return ViolationTracker({"no_helmet": "no_helmet"},
                            window_frames=kw.get("w", 5), min_hits=kw.get("h", 3),
                            forget_after_s=kw.get("f", 5.0),
                            dedup_s=kw.get("d", 30.0))


def run(tracker, frames, start=0.0, step=0.1):
    out = []
    for i, dets in enumerate(frames):
        out += tracker.update(dets, start + i * step)
    return out


def test_confirms_after_min_hits_and_only_once():
    t = make()
    events = run(t, [[det(1, "no_helmet")]] * 10)
    assert len(events) == 1
    assert events[0].track_id == 1 and events[0].type == "no_helmet"


def test_short_flicker_does_not_trigger():
    t = make()
    frames = [[det(1, "helmet")], [det(1, "no_helmet")], [det(1, "helmet")],
              [det(1, "no_helmet")], [det(1, "helmet")], [det(1, "helmet")]]
    assert run(t, frames) == []


def test_helmet_never_triggers():
    t = make()
    assert run(t, [[det(1, "helmet")]] * 20) == []


def test_separate_tracks_each_report():
    t = make()
    other = (0.5, 0.1, 0.6, 0.2)
    events = run(t, [[det(1, "no_helmet"), det(2, "no_helmet", bbox=other)]] * 5)
    assert sorted(e.track_id for e in events) == [1, 2]


def test_no_track_id_is_ignored():
    t = make()
    assert run(t, [[det(None, "no_helmet")]] * 10) == []


def test_confidence_is_mean_of_hits():
    t = make(w=3, h=3)
    events = run(t, [[det(1, "no_helmet", 0.8)], [det(1, "no_helmet", 0.9)],
                     [det(1, "no_helmet", 1.0)]])
    assert events[0].confidence == 0.9


def test_stale_track_is_forgotten_and_can_report_again():
    t = make(f=1.0, d=5.0)
    first = run(t, [[det(1, "no_helmet")]] * 3)
    assert len(first) == 1
    t.update([], now=10.0)              # 1 sn'den uzun görünmedi
    assert t.active_tracks == 0
    again = run(t, [[det(1, "no_helmet")]] * 3, start=11.0)
    assert len(again) == 1


# --- Kimlik değişimi koruması -------------------------------------------------

def test_id_switch_same_place_is_not_reported_again():
    # Kişi kayboldu, 2 sn sonra aynı yerde yeni track_id ile döndü.
    t = make()
    first = run(t, [[det(1, "no_helmet")]] * 5)
    again = run(t, [[det(7, "no_helmet")]] * 5, start=2.0)
    assert len(first) == 1 and again == []
    assert t.suppressed == 1


def test_id_switch_chain_is_one_event():
    # Aynı kişi art arda 1 -> 7 -> 9 numaralarını alsa da tek olay.
    t = make()
    events = run(t, [[det(1, "no_helmet")]] * 5)
    events += run(t, [[det(7, "no_helmet")]] * 5, start=2.0)
    events += run(t, [[det(9, "no_helmet")]] * 5, start=4.0)
    assert len(events) == 1


def test_neighbor_visible_at_same_time_is_reported():
    # İlk kişi hâlâ görünürken yanındaki ikinci kişi ayrı raporlanır.
    t = make()
    near = (0.2, 0.1, 0.3, 0.2)
    run(t, [[det(1, "no_helmet")]] * 5)
    events = run(t, [[det(1, "no_helmet"), det(2, "no_helmet", bbox=near)]] * 5, start=1.0)
    assert [e.track_id for e in events] == [2]


def test_nested_duplicate_box_on_same_head_is_one_event():
    # Model aynı kafaya iç içe iki kutu çizdi, tracker ikisine ayrı numara verdi.
    t = make()
    big, small = (0.57, 0.11, 0.71, 0.40), (0.60, 0.22, 0.68, 0.38)
    events = run(t, [[det(1, "no_helmet", bbox=big)]] * 5)
    events += run(t, [[det(1, "no_helmet", bbox=big), det(9, "no_helmet", bbox=small)]] * 5,
                  start=1.0)
    assert [e.track_id for e in events] == [1]


def test_new_track_far_away_is_reported():
    t = make()
    far = (0.7, 0.7, 0.8, 0.8)
    run(t, [[det(1, "no_helmet")]] * 5)
    events = run(t, [[det(2, "no_helmet", bbox=far)]] * 5, start=2.0)
    assert [e.track_id for e in events] == [2]


def test_same_place_after_dedup_window_is_reported():
    t = make(d=5.0)
    run(t, [[det(1, "no_helmet")]] * 5)
    events = run(t, [[det(2, "no_helmet")]] * 5, start=20.0)
    assert [e.track_id for e in events] == [2]