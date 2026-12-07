"""
Analytics for one station over a time window: KPIs, a state timeline and the incident list.
Pure functions over rows from the events table (no I/O), so they are easy to test.

  incident      an alarm episode: event kind "incident" (overload / supply lost / power spike) until ended_at
  time to screen  trigger_at -> detected_at  (input changed -> alarm shown; includes the safety hold)
  time to alert   trigger_at -> notified_at  (input changed -> first email / SMS accepted by the provider)
  time to ack     detected_at -> ack_at      (alarm shown -> operator tapped "I'm on it")
  uptime %        share of the time with data in which there was no alarm
  data availability %  share of the window with data (not grey); time before the first event is not counted
"""
from __future__ import annotations

from datetime import datetime, timezone

STATES = ("green", "amber", "red", "grey")


def _secs(a: datetime | None, b: datetime | None) -> float | None:
    if a is None or b is None:
        return None
    s = (b - a).total_seconds()
    return round(s, 1) if s >= 0 else None


def timing(e: dict) -> dict:
    """Derived timing of one incident event (seconds, or None when not known)."""
    start = e.get("trigger_at") or e.get("ts")
    return {"screenS": _secs(start, e.get("detected_at")),
            "alertS": _secs(start, e.get("notified_at")),
            "ackS": _secs(e.get("detected_at") or e.get("ts"), e.get("ack_at"))}


def segments(events: list[dict], before: dict | None, start: datetime, end: datetime) -> list[dict]:
    """State over [start, end] as consecutive pieces {from, to, state}. 'none' = before the first event."""
    state = before["to_state"] if before else "none"
    t = start
    out: list[dict] = []
    for e in events:
        if e.get("kind") == "nodata" or e["to_state"] == state:
            continue
        ts = max(start, min(end, e["ts"]))
        if ts > t:
            out.append({"from": t, "to": ts, "state": state})
        state, t = e["to_state"], ts
    if end > t:
        out.append({"from": t, "to": end, "state": state})
    return out


def compute(*, events: list[dict], before: dict | None, incidents: list[dict], start: datetime, end: datetime,
            now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    end = min(end, now)
    if end <= start:
        end = start
    segs = segments(events, before, start, end)
    per_state = {s: 0.0 for s in (*STATES, "none")}
    for s in segs:
        per_state[s["state"] if s["state"] in per_state else "grey"] += (s["to"] - s["from"]).total_seconds()
    known = per_state["green"] + per_state["amber"] + per_state["red"]
    counted = known + per_state["grey"]

    rows = []
    overload_s = 0.0
    for e in incidents:
        st = e.get("trigger_at") or e["ts"]
        en = e.get("ended_at")
        ongoing = en is None
        stop = min(en or now, end)
        overlap = (stop - max(st, start)).total_seconds()
        if overlap > 0:
            overload_s += overlap
        duration = e.get("duration_s")
        if duration is None:
            duration = ((en or now) - st).total_seconds()
        rows.append({"id": e["id"], "start": st, "end": en, "ongoing": ongoing,
                     "durationS": round(duration, 1), "message": e.get("message"),
                     "notified": e.get("sms_sent") or 0, "ackBy": e.get("ack_by"), "ackAt": e.get("ack_at"),
                     **timing(e)})
    started_in_window = [r for r in rows if start <= r["start"] <= end]

    def avg(key):
        vals = [r[key] for r in rows if r[key] is not None]
        return round(sum(vals) / len(vals), 1) if vals else None

    return {
        "from": start, "to": end,
        "kpis": {
            "incidents": len(started_in_window),
            "overloadMinutes": round(overload_s / 60, 1),
            "avgScreenS": avg("screenS"),
            "avgAlertS": avg("alertS"),
            "avgAckS": avg("ackS"),
            "acknowledged": sum(1 for r in rows if r["ackBy"]),
            "uptimePct": round(100 * (1 - per_state["red"] / known), 1) if known else None,
            "dataAvailabilityPct": round(100 * known / counted, 1) if counted else None,
            "secondsByState": {k: round(v) for k, v in per_state.items()},
        },
        "segments": segs,
        "incidents": rows,
    }
