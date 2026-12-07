"""Pitch features: acknowledge, time-to-alert, KPIs / analytics, incident report, station name."""
import time
from datetime import datetime, timedelta, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from live import LiveDemo
from live.analytics import compute, segments, timing
from live.notifier import ConsoleProvider
from live.settings import Settings

TOKEN = "secret-token"
T0 = datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)


def at(minutes):
    return T0 + timedelta(minutes=minutes)


def ev(i, minute, frm, to, kind="display", **kw):
    return {"id": i, "ts": at(minute), "from_state": frm, "to_state": to, "kind": kind, "message": kind,
            "sms_sent": kw.pop("sms_sent", 0), **kw}


# ---------------------------------------------------------------- analytics maths

def test_timing_of_an_incident():
    e = {"ts": at(0), "trigger_at": at(0), "detected_at": at(0) + timedelta(seconds=3.4),
         "notified_at": at(0) + timedelta(seconds=4.2), "ack_at": at(0) + timedelta(seconds=45.4)}
    assert timing(e) == {"screenS": 3.4, "alertS": 4.2, "ackS": 42.0}
    assert timing({"ts": at(0)}) == {"screenS": None, "alertS": None, "ackS": None}


def test_segments_and_kpis_over_a_window():
    events = [ev(1, 5, "grey", "green"),
              ev(2, 20, "green", "red", "incident"),
              ev(3, 30, "red", "green", "cleared"),
              ev(4, 40, "green", "grey"),
              ev(5, 42, "grey", "grey", "nodata"),
              ev(6, 50, "grey", "green")]
    incident = dict(events[1], trigger_at=at(20), detected_at=at(20) + timedelta(seconds=3),
                    notified_at=at(20) + timedelta(seconds=5), ended_at=at(30), duration_s=600,
                    ack_by="Anna", ack_at=at(20) + timedelta(seconds=45), sms_sent=1)
    res = compute(events=events, before=None, incidents=[incident], start=at(0), end=at(60), now=at(90))
    segs = [(s["state"], (s["to"] - s["from"]).total_seconds() / 60) for s in res["segments"]]
    assert segs == [("none", 5), ("green", 15), ("red", 10), ("green", 10), ("grey", 10), ("green", 10)]
    k = res["kpis"]
    assert k["incidents"] == 1 and k["overloadMinutes"] == 10.0 and k["acknowledged"] == 1
    assert k["uptimePct"] == round(100 * (1 - 10 / 45), 1)              # 45 min with data, 10 in alarm
    assert k["dataAvailabilityPct"] == round(100 * 45 / 55, 1)          # the 5 min before monitoring do not count
    assert (k["avgScreenS"], k["avgAlertS"], k["avgAckS"]) == (3.0, 5.0, 42.0)
    assert res["incidents"][0]["ackBy"] == "Anna" and res["incidents"][0]["durationS"] == 600


def test_ongoing_incident_counts_until_now_and_window_clips():
    before = ev(1, -30, "grey", "red", "incident")
    inc = dict(before, trigger_at=at(-30))
    res = compute(events=[], before=before, incidents=[inc], start=at(0), end=at(60), now=at(20))
    assert res["kpis"]["overloadMinutes"] == 20.0                       # window start .. now
    assert res["kpis"]["incidents"] == 1 and res["kpis"]["startedBefore"] == 1   # listed, began before the window
    assert res["incidents"][0]["ongoing"] is True and res["incidents"][0]["durationS"] == 50 * 60
    assert segments([], before, at(0), at(20)) == [{"from": at(0), "to": at(20), "state": "red"}]


# ---------------------------------------------------------------- end to end

def wait_for(fn, timeout=10.0, step=0.1):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(step)
    raise AssertionError("condition not met in time")


def make(tmp_path, db_url, cooldown=0):
    s = Settings(enabled=True, source="simulator", live_signal="di", di_alarm="overload",
                 sqlite_path=str(tmp_path / "p.db"), database_url=db_url, admin_token=TOKEN,
                 sms_always_notify=["+37499000111"], di_off_hold_s=2, di_on_hold_s=1, sms_cooldown_s=cooldown)
    demo = LiveDemo(s, provider=ConsoleProvider(s), start_mqtt=False)
    app = FastAPI(lifespan=demo.lifespan)
    app.include_router(demo.router)
    return app


def test_incident_timing_ack_analytics_and_report(tmp_path, db_url):
    auth = {"Authorization": f"Bearer {TOKEN}"}
    with TestClient(make(tmp_path, db_url)) as c:
        assert c.get("/api/live/state").json()["station"]["name"] == "GreenTech Academy Substation"
        wait_for(lambda: c.get("/api/live/state").json()["status"] == "green", timeout=8)
        assert c.post("/api/live/ack", json={"name": "Anna"}).status_code == 409        # nothing to acknowledge

        c.post("/api/demo/admin/sim/supply", json={"on": True}, headers=auth)            # lamp on: overload
        inc = wait_for(lambda: (c.get("/api/live/incident").json()["incident"] or {}).get("alertS") is not None
                       and c.get("/api/live/incident").json()["incident"], timeout=10)
        assert inc["kind"] == "incident" and 1.5 <= inc["screenS"] <= 5 and inc["alertS"] >= inc["screenS"]
        assert inc["ackBy"] is None and inc["endedAt"] is None

        r = c.post("/api/live/ack", json={"name": "  Anna  "})
        assert r.status_code == 200 and r.json()["ackBy"] == "Anna" and r.json()["ackS"] >= 0
        assert c.post("/api/live/ack", json={"name": "Bob"}).json()["detail"] == "already_acknowledged"

        c.post("/api/demo/admin/sim/supply", json={"on": False}, headers=auth)           # lamp off: normal
        wait_for(lambda: c.get("/api/live/incident").json()["incident"]["endedAt"] is not None, timeout=10)
        assert c.post("/api/live/ack", json={"name": "Bob"}).json()["detail"] in ("already_acknowledged", "incident_ended")

        a = c.get("/api/live/analytics?hours=1").json()
        k = a["kpis"]
        assert k["incidents"] == 1 and k["acknowledged"] == 1 and k["overloadMinutes"] > 0
        assert k["avgAlertS"] is not None and k["uptimePct"] < 100
        i = a["incidents"][0]
        assert i["ackBy"] == "Anna" and i["notified"] == 1 and i["recipients"] == ["+374 •• ••• 111"]
        assert {s["state"] for s in a["segments"]} >= {"green", "red"}
        assert a["station"]["name"] == "GreenTech Academy Substation" and a["timeZone"] == "Asia/Yerevan"

        now_local = datetime.now(timezone.utc).astimezone(Settings().zone)
        q = f"from={(now_local - timedelta(hours=1)):%Y-%m-%dT%H:%M}&to={(now_local + timedelta(minutes=1)):%Y-%m-%dT%H:%M}"
        assert c.get(f"/api/live/analytics?{q}").json()["kpis"]["incidents"] == 1
        assert c.get("/api/live/analytics?from=garbage").status_code == 400

        csv = c.get("/api/live/report.csv?hours=1")
        assert csv.status_code == 200 and "attachment" in csv.headers["content-disposition"]
        body = csv.text
        assert "GreenTech Academy Substation - incident report" in body and "Anna" in body and "+374 •• ••• 111" in body
        assert c.get("/analytics").status_code == 200

        feed = c.get("/api/live/events").json()["events"]
        lit = [e for e in feed if e["kind"] == "incident"][0]
        assert lit["ackBy"] == "Anna" and lit["alertS"] is not None


def test_legacy_station_name_is_replaced(monkeypatch):
    monkeypatch.setenv("DEMO_STATION_NAME", "DigiTech Substation")
    assert Settings.from_env().station_name == "GreenTech Academy Substation"
    monkeypatch.setenv("DEMO_STATION_NAME", "Another Site")
    assert Settings.from_env().station_name == "Another Site"


def test_every_red_stretch_counts_even_rows_without_kind():
    """Rows written before the incident columns existed (kind NULL) still count: red on the bar = incident."""
    before = {"id": 1, "ts": at(-10), "from_state": "green", "to_state": "red", "kind": None, "message": "old", "sms_sent": 2}
    events = [{"id": 2, "ts": at(30), "from_state": "red", "to_state": "grey", "kind": None, "message": "x", "sms_sent": 0},
              {"id": 3, "ts": at(40), "from_state": "grey", "to_state": "green", "kind": None, "message": "x", "sms_sent": 0},
              {"id": 4, "ts": at(50), "from_state": "green", "to_state": "red", "kind": None, "message": "x", "sms_sent": 0}]
    res = compute(events=events, before=before, start=at(0), end=at(60), now=at(60))
    k = res["kpis"]
    assert k["overloadMinutes"] == 40.0                                  # 0..30 and 50..60
    assert k["incidents"] == 2 and k["startedBefore"] == 1              # same as the list; one began earlier
    assert [(r["id"], r["ongoing"], r["durationS"]) for r in res["incidents"]] == [(1, False, 40 * 60), (4, True, 600)]
    assert res["incidents"][0]["notified"] == 2
    assert k["overloadMinutes"] * 60 == k["secondsByState"]["red"]       # KPIs match the timeline


def test_ack_only_while_ongoing_and_not_sent_reason(tmp_path, db_url):
    """Back to normal: no more "I'm on it". A second overload inside the cooldown alerts nobody,
    and analytics says why."""
    auth = {"Authorization": f"Bearer {TOKEN}"}
    with TestClient(make(tmp_path, db_url, cooldown=600)) as c:
        wait_for(lambda: c.get("/api/live/state").json()["status"] == "green", timeout=8)
        for _ in range(2):
            c.post("/api/demo/admin/sim/supply", json={"on": True}, headers=auth)
            wait_for(lambda: c.get("/api/live/state").json()["status"] == "red", timeout=10)
            time.sleep(0.5)
            c.post("/api/demo/admin/sim/supply", json={"on": False}, headers=auth)
            wait_for(lambda: c.get("/api/live/state").json()["status"] == "green", timeout=10)
        wait_for(lambda: c.get("/api/live/incident").json()["incident"]["endedAt"] is not None, timeout=10)
        assert c.post("/api/live/ack", json={"name": "Anna"}).json()["detail"] == "incident_ended"
        rows = wait_for(lambda: (lambda r: len(r) == 2 and r)(c.get("/api/live/analytics?hours=1").json()["incidents"]))
        first, second = rows
        assert first["notified"] == 1 and first["notSentReason"] is None
        assert second["notified"] == 0 and second["notSentReason"] == "cooldown"
        assert "cooldown" in c.get("/api/live/report.csv?hours=1").text
