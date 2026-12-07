"""
Analytics for one station over a time window: KPIs, a state timeline and the incident list.
Pure functions over rows from the events table (no I/O), so they are easy to test.

  incident      an alarm episode: one stretch of RED on the timeline (overload / supply lost / power spike)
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


def _episodes(events: list[dict], before: dict | None, incidents: list[dict], now: datetime) -> list[dict]:
    """Every stretch of RED on the timeline is one incident, whatever the row's kind (rows written before
    the incident columns existed count too). The row that turned the state red supplies the timing,
    notified count and acknowledgement; an incident row with the same id (fuller data) wins."""
    by_id = {e["id"]: e for e in incidents}
    open_ep: dict | None = None
    out: list[dict] = []
    state = before["to_state"] if before else "none"
    if state == "red":
        row = before
        if before.get("from_state") == "red":              # `before` only repeats red: use the incident that began it
            older = [i for i in incidents if i["ts"] <= before["ts"]]
            row = older[-1] if older else before
        open_ep = {"row": by_id.get(row["id"], row), "end": None}
    for e in events:
        if e.get("kind") == "nodata" or e["to_state"] == state:
            continue
        if e["to_state"] == "red":
            open_ep = {"row": by_id.get(e["id"], e), "end": None}
        elif state == "red" and open_ep:
            open_ep["end"] = e["ts"]
            out.append(open_ep)
            open_ep = None
        state = e["to_state"]
    if open_ep:
        out.append(open_ep)
    return out


def compute(*, events: list[dict], before: dict | None, start: datetime, end: datetime,
            incidents: list[dict] | None = None, now: datetime | None = None) -> dict:
    """KPIs over [start, end], all derived from the same state timeline that the page draws:
      incidents        RED stretches inside the window (also ones that began earlier; startedBefore counts those)
      overloadMinutes  minutes of RED inside the window (ongoing ones count up to now)
      uptimePct        100 - RED share of the time with data (grey and before-monitoring time not counted)
      dataAvailabilityPct  share of the monitored time with data (not grey)
      averages         over the incidents listed (those overlapping the window)"""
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
    for ep in _episodes(events, before, incidents or [], now):
        e, en = ep["row"], ep["end"]
        st = e.get("trigger_at") or e["ts"]
        rows.append({"id": e["id"], "start": st, "end": en, "ongoing": en is None,
                     "durationS": round(((en or now) - st).total_seconds(), 1), "message": e.get("message"),
                     "notified": e.get("sms_sent") or 0, "ackBy": e.get("ack_by"), "ackAt": e.get("ack_at"),
                     **timing(e)})
    started_in_window = [r for r in rows if start <= r["start"] <= end]

    def avg(key):
        vals = [r[key] for r in rows if r[key] is not None]
        return round(sum(vals) / len(vals), 1) if vals else None

    return {
        "from": start, "to": end,
        "kpis": {
            "incidents": len(rows),                                   # every incident on the timeline (= the list)
            "startedBefore": len(rows) - len(started_in_window),      # of those, already running when the range began
            "overloadMinutes": round(per_state["red"] / 60, 1),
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
