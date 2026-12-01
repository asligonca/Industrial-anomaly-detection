import json
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select

from app.agents.tools import MAX_LIMIT, TOOLS, run_tool
from app.models import AlarmAction, AnomalyEvent, AuditLog, Camera, Zone
from app.models.enums import EVENT_TYPE_SEVERITY, EventStatus, EventType, ZoneRuleType

ISTANBUL = ZoneInfo("Europe/Istanbul")


def _event(camera, event_type, status, created_at, zone=None, snapshot_path=None):
    return AnomalyEvent(
        camera_id=camera.id,
        zone_id=zone.id if zone else None,
        type=event_type,
        severity=EVENT_TYPE_SEVERITY[event_type],
        confidence=0.876,
        bbox=[0.1, 0.2, 0.3, 0.4],
        track_id=3,
        model_version="yolo11s-helmet-v1",
        snapshot_path=snapshot_path,
        status=status,
        created_at=created_at,
    )


@pytest.fixture
def now():
    return datetime.now(UTC).replace(microsecond=0)


@pytest.fixture
def data(db_session, operator_user, now):
    """Üç kamera (biri pasif), bir bölge, beş olay ve bir durum kaydı.

    e_old UTC 20 Kasım 21:30'da: İstanbul saatiyle 21 Kasım 00:30 (gün sınırı).
    """
    c1 = Camera(name="Üretim Hattı A", area="Üretim", location="Hol A")
    c2 = Camera(name="İç Depo", area="Depo", stream_url="rtsp://u:gizli@10.0.0.2/s")
    c3 = Camera(name="Eski Kapı", area="Depo", is_active=False)
    db_session.add_all([c1, c2, c3])
    db_session.flush()
    zone = Zone(
        camera_id=c1.id,
        name="KKD alanı",
        rule_type=ZoneRuleType.ppe_helmet_vest,
        polygon=[[0.1, 0.1], [0.5, 0.1], [0.5, 0.5]],
    )
    db_session.add(zone)
    db_session.flush()
    events = {
        "recent_new": _event(
            c1, EventType.no_helmet, EventStatus.new, now - timedelta(minutes=10), zone, "a.jpg"
        ),
        "recent_reviewing": _event(
            c1, EventType.restricted_zone, EventStatus.reviewing, now - timedelta(minutes=30)
        ),
        "hour_ago": _event(c2, EventType.no_vest, EventStatus.confirmed, now - timedelta(hours=2)),
        "false_alarm": _event(
            c2, EventType.no_helmet, EventStatus.false_alarm, now - timedelta(days=1)
        ),
        "old": _event(
            c1, EventType.no_helmet, EventStatus.new, datetime(2026, 11, 20, 21, 30, tzinfo=UTC)
        ),
    }
    db_session.add_all(events.values())
    db_session.flush()
    db_session.add(
        AlarmAction(
            event_id=events["recent_reviewing"].id,
            user_id=operator_user.id,
            from_status=EventStatus.new,
            to_status=EventStatus.reviewing,
            note="Bakılıyor",
            created_at=now - timedelta(minutes=20),
        )
    )
    db_session.commit()
    return {"cameras": (c1, c2, c3), "zone": zone, "events": events}


def _codes(result):
    return [item["code"] for item in result["items"]]


def _code(event):
    return f"OLY-{event.id:03d}"


class TestRegistry:
    def test_every_tool_has_description_and_schema(self):
        assert set(TOOLS) == {
            "get_events",
            "get_event_summary",
            "get_camera_status",
            "acknowledge_alarm",
        }
        for name, tool in TOOLS.items():
            assert tool.name == name
            assert tool.description
            schema = tool.input_model.model_json_schema(by_alias=True)
            assert schema["type"] == "object"

    def test_get_events_schema_uses_from_alias(self):
        properties = TOOLS["get_events"].input_model.model_json_schema(by_alias=True)["properties"]
        assert "from" in properties
        assert "from_" not in properties

    def test_unknown_tool_returns_error(self, db_session):
        assert run_tool(db_session, "delete_everything", {}) == {
            "error": "Bilinmeyen araç: delete_everything"
        }

    def test_invalid_argument_returns_error(self, db_session):
        result = run_tool(db_session, "get_events", {"type": ["smoke"]})
        assert result["error"].startswith("Geçersiz argüman: type.0")

    def test_unknown_argument_returns_error(self, db_session):
        result = run_tool(db_session, "get_event_summary", {"event_id": 1, "x": 2})
        assert "error" in result

    def test_results_are_json_serializable(self, db_session, data):
        event_id = data["events"]["recent_new"].id
        for name, args in [
            ("get_events", {}),
            ("get_event_summary", {"event_id": event_id}),
            ("get_camera_status", {}),
            ("acknowledge_alarm", {"event_id": event_id}),
        ]:
            json.dumps(run_tool(db_session, name, args))


class TestGetEvents:
    def test_all_newest_first(self, db_session, data):
        events = data["events"]
        result = run_tool(db_session, "get_events", {})
        assert result["total"] == 5
        assert result["by_type"] == {"no_helmet": 3, "no_vest": 1, "restricted_zone": 1}
        assert _codes(result) == [
            _code(events[key])
            for key in ("recent_new", "recent_reviewing", "hour_ago", "false_alarm", "old")
        ]

    def test_item_shape_and_local_time(self, db_session, data):
        result = run_tool(db_session, "get_events", {"area": "Üretim", "status": ["new"]})
        old = next(item for item in result["items"] if item["id"] == data["events"]["old"].id)
        assert old == {
            "id": data["events"]["old"].id,
            "code": _code(data["events"]["old"]),
            "camera": "Üretim Hattı A",
            "area": "Üretim",
            "type": "no_helmet",
            "severity": "high",
            "status": "new",
            "created_at": "2026-11-20T21:30:00Z",
            "created_at_local": "2026-11-21T00:30:00+03:00",
        }

    def test_since_minutes(self, db_session, data):
        events = data["events"]
        result = run_tool(db_session, "get_events", {"since_minutes": 60})
        assert result["total"] == 2
        assert _codes(result) == [_code(events["recent_new"]), _code(events["recent_reviewing"])]

    def test_since_minutes_with_area(self, db_session, data):
        result = run_tool(db_session, "get_events", {"since_minutes": 180, "area": "Depo"})
        assert _codes(result) == [_code(data["events"]["hour_ago"])]

    def test_from_to_inclusive_with_timezone(self, db_session, data):
        result = run_tool(
            db_session,
            "get_events",
            {"from": "2026-11-21T00:00:00+03:00", "to": "2026-11-21T00:30:00+03:00"},
        )
        assert _codes(result) == [_code(data["events"]["old"])]

    def test_camera_id(self, db_session, data):
        c2 = data["cameras"][1]
        result = run_tool(db_session, "get_events", {"camera_id": c2.id})
        assert result["total"] == 2
        assert {item["camera"] for item in result["items"]} == {"İç Depo"}

    def test_type_and_status_lists(self, db_session, data):
        result = run_tool(
            db_session,
            "get_events",
            {"type": ["no_helmet", "restricted_zone"], "status": ["new", "reviewing"]},
        )
        assert result["total"] == 3
        assert result["by_type"] == {"no_helmet": 2, "restricted_zone": 1}

    def test_no_match(self, db_session, data):
        result = run_tool(db_session, "get_events", {"area": "Yok"})
        assert result == {"total": 0, "by_type": {}, "items": []}

    def test_limit_keeps_total(self, db_session, data):
        result = run_tool(db_session, "get_events", {"limit": 2})
        assert len(result["items"]) == 2
        assert result["total"] == 5
        assert sum(result["by_type"].values()) == 5

    def test_limit_clamped_to_max(self, db_session, data, now):
        camera = data["cameras"][0]
        db_session.add_all(
            _event(camera, EventType.no_vest, EventStatus.new, now - timedelta(days=3, minutes=i))
            for i in range(MAX_LIMIT + 5)
        )
        db_session.commit()
        result = run_tool(db_session, "get_events", {"limit": 500})
        assert len(result["items"]) == MAX_LIMIT
        assert result["total"] == MAX_LIMIT + 10

    def test_default_limit(self, db_session, data, now):
        camera = data["cameras"][0]
        db_session.add_all(
            _event(camera, EventType.no_vest, EventStatus.new, now - timedelta(days=3, minutes=i))
            for i in range(30)
        )
        db_session.commit()
        assert len(run_tool(db_session, "get_events", {})["items"]) == 20

    def test_zero_limit_is_invalid(self, db_session, data):
        assert "error" in run_tool(db_session, "get_events", {"limit": 0})

    def test_since_minutes_and_from_together(self, db_session, data):
        result = run_tool(
            db_session, "get_events", {"since_minutes": 60, "from": "2026-11-21T00:00:00Z"}
        )
        assert result == {"error": "`since_minutes` ve `from` birlikte verilemez"}

    def test_from_after_to(self, db_session, data):
        result = run_tool(
            db_session,
            "get_events",
            {"from": "2026-11-22T00:00:00Z", "to": "2026-11-21T00:00:00Z"},
        )
        assert result == {"error": "`from`, `to`'dan sonra olamaz"}

    def test_naive_datetime_is_invalid(self, db_session, data):
        assert "error" in run_tool(db_session, "get_events", {"from": "2026-11-21T00:00:00"})


class TestGetEventSummary:
    def test_detail_with_history(self, db_session, data, now):
        event = data["events"]["recent_reviewing"]
        result = run_tool(db_session, "get_event_summary", {"event_id": event.id})
        assert result["code"] == _code(event)
        assert result["camera"] == "Üretim Hattı A"
        assert result["location"] == "Hol A"
        assert result["zone"] is None
        assert result["status"] == "reviewing"
        assert result["severity"] == "critical"
        assert result["confidence"] == 0.88
        assert result["has_snapshot"] is False
        acted_at = now - timedelta(minutes=20)
        assert result["history"] == [
            {
                "from_status": "new",
                "to_status": "reviewing",
                "note": "Bakılıyor",
                "user": "operator",
                "created_at": acted_at.isoformat().replace("+00:00", "Z"),
                "created_at_local": acted_at.astimezone(ISTANBUL).isoformat(),
            }
        ]

    def test_zone_and_snapshot_without_path(self, db_session, data):
        event = data["events"]["recent_new"]
        result = run_tool(db_session, "get_event_summary", {"event_id": event.id})
        assert result["zone"] == "KKD alanı"
        assert result["has_snapshot"] is True
        assert result["history"] == []
        assert "a.jpg" not in json.dumps(result)

    def test_local_time(self, db_session, data):
        event = data["events"]["old"]
        result = run_tool(db_session, "get_event_summary", {"event_id": event.id})
        assert result["created_at"] == "2026-11-20T21:30:00Z"
        assert result["created_at_local"] == "2026-11-21T00:30:00+03:00"

    def test_missing_event(self, db_session, data):
        assert run_tool(db_session, "get_event_summary", {"event_id": 999}) == {
            "error": "OLY-999 bulunamadı"
        }


class TestGetCameraStatus:
    def test_cameras_with_open_counts(self, db_session, data, now):
        c1, c2, c3 = data["cameras"]
        last_at = now - timedelta(minutes=10)
        result = run_tool(db_session, "get_camera_status", {})
        assert result["total"] == 3
        assert result["active"] == 2
        by_id = {item["id"]: item for item in result["items"]}
        assert by_id[c1.id]["code"] == f"KAM-{c1.id:02d}"
        assert by_id[c1.id]["open_events"] == 3
        assert by_id[c1.id]["last_event_at"] == last_at.isoformat().replace("+00:00", "Z")
        assert by_id[c1.id]["last_event_at_local"] == last_at.astimezone(ISTANBUL).isoformat()
        assert by_id[c2.id]["open_events"] == 0
        assert by_id[c3.id] == {
            "id": c3.id,
            "code": f"KAM-{c3.id:02d}",
            "name": "Eski Kapı",
            "area": "Depo",
            "location": None,
            "is_active": False,
            "open_events": 0,
            "last_event_at": None,
            "last_event_at_local": None,
        }

    def test_stream_url_not_returned(self, db_session, data):
        result = run_tool(db_session, "get_camera_status", {})
        assert "gizli" not in json.dumps(result)
        assert all("stream_url" not in item for item in result["items"])

    def test_no_cameras(self, db_session):
        assert run_tool(db_session, "get_camera_status", {}) == {
            "total": 0,
            "active": 0,
            "items": [],
        }


class TestAcknowledgeAlarm:
    def _counts(self, db_session):
        return (
            db_session.scalar(select(func.count()).select_from(AlarmAction)),
            db_session.scalar(select(func.count()).select_from(AuditLog)),
        )

    def test_new_event_returns_action_without_changing_status(self, db_session, data):
        event = data["events"]["recent_new"]
        before = self._counts(db_session)
        result = run_tool(db_session, "acknowledge_alarm", {"event_id": event.id})
        assert result == {"action": {"type": "acknowledge_alarm", "event_id": event.id}}
        db_session.expire_all()
        assert db_session.get(AnomalyEvent, event.id).status == EventStatus.new
        assert self._counts(db_session) == before

    def test_reviewing_event(self, db_session, data):
        event = data["events"]["recent_reviewing"]
        result = run_tool(db_session, "acknowledge_alarm", {"event_id": event.id})
        assert result == {"error": f"{_code(event)} zaten inceleniyor"}

    @pytest.mark.parametrize("key", ["hour_ago", "false_alarm"])
    def test_closed_event(self, db_session, data, key):
        event = data["events"][key]
        status = event.status.value
        result = run_tool(db_session, "acknowledge_alarm", {"event_id": event.id})
        assert result == {
            "error": (
                f"{_code(event)} kapanmış ({status}), yeniden açmak için olay detayını kullanın"
            )
        }
        db_session.expire_all()
        assert db_session.get(AnomalyEvent, event.id).status == status

    def test_missing_event(self, db_session, data):
        assert run_tool(db_session, "acknowledge_alarm", {"event_id": 999}) == {
            "error": "OLY-999 bulunamadı"
        }
