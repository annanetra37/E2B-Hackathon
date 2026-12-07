"""
The live pipeline, running inside the web process (single replica, §2):

  MQTT (or simulator) -> parse/normalise -> batched insert -> alarm engine -> SSE fan-out
                                                                   └── RED entry -> SMS fan-out

Two signals (LIVE_SIGNAL):
  power  energy meter readings (W, A, V, ...) -> alarm.AlarmEngine (power spikes)
  di     on/off from the gateway's digital input via tools/di_bridge.py -> alarm_di.DiAlarmEngine
         (supply lost / restored; the confirmed state is persisted so restarts never re-send SMS)
"""
from __future__ import annotations

import asyncio
import json
import logging
import secrets
import time
from collections import deque
from datetime import datetime, timezone

from . import advice, alarm, alarm_di, analytics
from .alarm import AlarmEngine, Transition
from .alarm_di import DiAlarmEngine, DiTransition
from .mqtt_client import MqttIngestor
from .notifier import Notifier, mask_address, mask_phone, normalize_email, normalize_phone, phone_hash
from .parser import iso, parse, parse_di, parse_status, parse_ts
from .settings import Settings
from .simulator import MeterSimulator
from .store import Store

log = logging.getLogger("live")

MAX_HISTORY_POINTS = 600


def _epoch(ts_iso: str) -> float:
    dt = parse_ts(ts_iso)
    return dt.timestamp() if dt else time.time()


def _dt(epoch: float) -> datetime:
    return datetime.fromtimestamp(epoch, tz=timezone.utc)


def event_out(e: dict) -> dict:
    ts = e["ts"]
    def t(v):
        return iso(v) if isinstance(v, datetime) else v
    return {"id": e["id"], "ts": t(ts), "fromState": e["from_state"],
            "toState": e["to_state"], "peakW": e["peak_power_w"], "message": e["message"],
            "smsSent": e["sms_sent"] or 0, "endedAt": t(e.get("ended_at")), "durationS": e.get("duration_s"),
            "kind": e.get("kind"), "triggerAt": t(e.get("trigger_at")), "detectedAt": t(e.get("detected_at")),
            "notifiedAt": t(e.get("notified_at")), "ackBy": e.get("ack_by"), "ackAt": t(e.get("ack_at")),
            **(analytics.timing(e) if e.get("kind") == "incident" else {})}


def reading_out(row: dict) -> dict:
    """DB row -> the normalised reading shape used by the API."""
    ts = row["ts"]
    return {"ts": iso(ts) if isinstance(ts, datetime) else ts, "voltageV": row.get("voltage_v"),
            "currentA": row.get("current_a"), "powerW": row.get("power_w"), "pf": row.get("pf"),
            "freqHz": row.get("freq_hz"), "energyKwh": row.get("energy_kwh"),
            "supplyOn": None if row.get("di") is None else bool(row.get("di")),
            "late": bool(row.get("late")), "source": row.get("source")}


def downsample(points: list[dict], max_points: int = MAX_HISTORY_POINTS) -> list[dict]:
    """Keep the chart light; each bucket keeps its highest-power reading so spikes stay visible."""
    if len(points) <= max_points:
        return points
    size = len(points) / max_points
    out = []
    for i in range(max_points):
        bucket = points[int(i * size):int((i + 1) * size)] or [points[min(int(i * size), len(points) - 1)]]
        if any(p.get("powerW") is not None for p in bucket):
            out.append(max(bucket, key=lambda p: p.get("powerW") or 0))
        else:                                   # on/off data: keep an "off" visible
            out.append(min(bucket, key=lambda p: 1 if p.get("supplyOn") is not False else 0))
    return out


class LiveService:
    def __init__(self, settings: Settings, store: Store | None = None, provider=None, start_mqtt: bool = True):
        self.s = settings
        self.store = store
        self._provider = provider
        self.start_mqtt = start_mqtt
        self.source = settings.source if settings.source in ("live", "simulator") else "live"
        self.di = settings.live_signal == "di"
        self.engine = DiAlarmEngine(settings) if self.di else AlarmEngine(settings.thresholds, settings.stale_after_s)
        self.sim = MeterSimulator(settings.station_id)
        # simulator starts in the "all is well" position: supply ON (outage mode) / lamp OFF (overload mode)
        self.sim.supply_on = settings.di_alarm != "overload" if settings.live_signal == "di" else True
        self.notifier: Notifier | None = None
        self.mqtt: MqttIngestor | None = None
        self.loop: asyncio.AbstractEventLoop | None = None
        self.clients: set[asyncio.Queue] = set()
        self.last_reading: dict | None = None
        self.last_reading_at: float | None = None
        self.buffer: list[dict] = []
        self.red_event_id: int | None = None
        self.transitions: asyncio.Queue | None = None
        self.tasks: list[asyncio.Task] = []
        self.started_at = time.time()
        self.counters = {"parsed": 0, "rejected": 0, "late": 0, "ignoredLive": 0, "stored": 0, "dbErrors": 0}
        self.admin_log: deque = deque(maxlen=50)
        self.db_error: str | None = None
        self.welcome_failed = 0
        self.episode: advice.Episode | None = None
        self.alert_tasks: dict[int, asyncio.Task] = {}
        self.last_sms_preview: dict | None = None
        # DI bridge diagnostics
        self.bridge_online: bool | None = None
        self.bridge_status_at: float | None = None
        self.last_seq: int | None = None
        self.seq_gaps = 0
        self.bridge_restarts = 0

    # ================================================================== lifecycle
    async def start(self) -> None:
        self.loop = asyncio.get_running_loop()
        if self.store is None:
            self.store = await asyncio.to_thread(Store, self.s.database_url, self.s.sqlite_path)
        log.info("live demo storage: %s", self.store.kind)
        self.notifier = Notifier(self.s, self.store, self._provider)
        self.transitions = asyncio.Queue()
        try:
            last = await asyncio.to_thread(self.store.last_reading, self.s.station_id)
            if last:
                self.last_reading = reading_out(last)
        except Exception as e:
            log.warning("could not load last reading: %s", e)
        if self.di:
            await self._load_di_state()
        if self.start_mqtt and self.s.mqtt_url:
            self.mqtt = MqttIngestor(self.s.mqtt_url, self.s.mqtt_topic, self.s.mqtt_client_id,
                                     self.s.mqtt_username, self.s.mqtt_password,
                                     on_message=self.on_mqtt_message, loop=self.loop,
                                     extra_topics=[self.s.status_topic] if self.di else None)
            self.mqtt.start()
        elif not self.s.mqtt_url:
            log.warning("MQTT_URL not set: live source has no data (use DEMO_SOURCE=simulator for Plan B)")
        self.tasks = [asyncio.create_task(c) for c in
                      (self._ticker(), self._flusher(), self._transition_worker(), self._maintenance())]
        self._check_templates()

    async def stop(self) -> None:
        tasks = self.tasks + list(self.alert_tasks.values())
        for t in tasks:
            t.cancel()
        if tasks:                                   # let them finish cancelling before the database closes
            await asyncio.gather(*tasks, return_exceptions=True)
        if self.mqtt:
            self.mqtt.stop()
        await self._flush()
        if self.store:
            await asyncio.to_thread(self.store.close)   # waits for any query still running in a worker thread

    async def _load_di_state(self) -> None:
        """The last confirmed on/off state, so a restart compares against it (no repeated SMS)."""
        try:
            st = await asyncio.to_thread(self.store.load_state, self.s.station_id)
        except Exception as e:
            log.warning("could not load DI state: %s", e)
            return
        if not st:
            return
        e = self.engine
        e.confirmed = st["confirmed"] if st["confirmed"] in (alarm_di.GREEN, alarm_di.RED) else None
        e.confirmed_since = st["since"].timestamp() if st.get("since") else None
        e.outage_started = (st["outage_started"].timestamp() if st.get("outage_started") and
                            e.confirmed == alarm_di.RED else None)
        self.red_event_id = st.get("outage_event_id") if e.confirmed == alarm_di.RED else None
        log.info("DI state restored: %s since %s", e.confirmed, st.get("since"))

    async def _save_di_state(self) -> None:
        e = self.engine
        try:
            await asyncio.to_thread(self.store.save_state, self.s.station_id, e.confirmed,
                                    _dt(e.confirmed_since) if e.confirmed_since else None,
                                    _dt(e.outage_started) if e.outage_started else None,
                                    self.red_event_id if e.confirmed == alarm_di.RED else None)
        except Exception as ex:
            log.warning("could not save DI state: %s", ex)

    def _check_templates(self) -> None:
        from .notifier import is_gsm7
        sample = self.notifier.alert_text(12345, None, 12345)
        if len(sample) > 160:
            log.warning("SMS_TEMPLATE renders to %d characters (> 160): it will be split", len(sample))
        if not is_gsm7(sample):
            log.warning("SMS_TEMPLATE contains non GSM-7 characters: limit drops to 70 per SMS")

    # ================================================================== input
    def on_mqtt_message(self, topic: str, payload: bytes) -> None:
        """Runs on the event loop (called via call_soon_threadsafe from the MQTT thread)."""
        if self.s.status_topic and topic == self.s.status_topic:
            self._on_bridge_status(payload)          # online / offline (last will): not a reading
            return
        if self.di:
            reading = parse_di(payload, field=self.s.field_di, station_id=self.s.station_id,
                               late_after_s=self.s.late_after_s, device_time=self.s.device_time)
        else:
            reading = parse(payload, fmt=self.s.payload_format, fields=self.s.fields, station_id=self.s.station_id,
                            late_after_s=self.s.late_after_s, device_time=self.s.device_time)
        if reading is None:
            self.counters["rejected"] += 1
            return
        self.counters["parsed"] += 1
        if self.di:
            self._track_seq(reading.get("seq"))
            self.bridge_online = True if self.bridge_online is None else self.bridge_online
        if self.source != "live":
            self.counters["ignoredLive"] += 1        # gateway is alive, but the simulator is on air
            return
        try:
            reading["raw"] = json.loads(payload)
        except Exception:
            reading["raw"] = None
        self.handle_reading(reading)

    def _on_bridge_status(self, payload: bytes) -> None:
        online = parse_status(payload)
        if online is None:
            return
        if online != self.bridge_online:
            log.info("DI bridge is %s", "online" if online else "OFFLINE")
        self.bridge_online, self.bridge_status_at = online, time.time()
        self.broadcast("status", self.status_payload())

    def _track_seq(self, seq: int | None) -> None:
        """seq counts up per message and restarts at 0 with the bridge: a jump = lost messages."""
        if seq is None:
            return
        if self.last_seq is not None:
            if seq > self.last_seq + 1:
                self.seq_gaps += seq - self.last_seq - 1
            elif seq < self.last_seq:
                self.bridge_restarts += 1
        self.last_seq = seq

    def handle_reading(self, r: dict) -> None:
        """One normalised reading from either source."""
        self.buffer.append(r)
        public = {k: v for k, v in r.items() if k != "raw"}
        if r.get("late"):
            self.counters["late"] += 1
        else:
            self.last_reading = public
            self.last_reading_at = time.time()
        self.broadcast("reading", public)
        if self.episode is not None and not r.get("late"):
            self.episode.add(public, _epoch(r["ts"]))
        if self.di:
            on = r.get("supplyOn")                  # the gateway input itself: di1 = 1 / 0
            # the engine's GREEN = "all is well": supply on (outage mode) or lamp off (overload mode)
            value = None if on is None else (on if self.s.di_alarm == "outage" else not on)
        else:
            value = r.get("powerW")
        trs = self.engine.on_reading(_epoch(r["ts"]), value, time.time(), bool(r.get("late")))
        for tr in trs:
            self._queue_transition(tr)

    def _queue_transition(self, tr) -> None:
        if tr is None:
            return
        if isinstance(tr, list):
            for t in tr:
                self._queue_transition(t)
            return
        if isinstance(tr, DiTransition):
            self._attach_di_texts(tr)
        else:
            self._attach_episode(tr)
        self.broadcast("status", self.status_payload())
        self.transitions.put_nowait(tr)

    def _attach_episode(self, tr: Transition) -> None:
        """Freeze what the meter measured into the transition and build the SMS text now,
        so the message describes exactly this moment."""
        s = self.s
        t = self.notifier.fmt_time(_dt(tr.ts))
        if tr.entered_red:
            reading = self.last_reading or {"powerW": tr.power_w}
            self.episode = advice.Episode.start(reading, tr.started_ts or tr.ts, tr.usual_w, tr.ts)
            tr.episode = self.episode
            if s.sms_style == "tailored":
                tr.sms_text = advice.alert_sms(self.episode, station=s.station_name, time=t,
                                               rated_a=s.circuit_rated_a, tariff=s.tariff_per_kwh,
                                               currency=s.tariff_currency)
        elif tr.left_red:
            ep, self.episode = self.episode, None
            tr.episode = ep
            if ep is None:
                return
            if tr.to_state == alarm.GREY:
                tr.sms_text = advice.lost_sms(ep, station=s.station_name, time=t)
            elif s.sms_style == "tailored":
                now_w = (self.last_reading or {}).get("powerW", tr.power_w)
                tr.sms_text = advice.recovery_sms(ep, station=s.station_name, time=t, now_w=now_w,
                                                  ended_ts=tr.dropped_ts or tr.ts, rated_a=s.circuit_rated_a,
                                                  tariff=s.tariff_per_kwh, currency=s.tariff_currency)
            else:
                tr.sms_text = self.notifier.recovery_template_text(tr.power_w or 0, _dt(tr.ts))

    def _attach_di_texts(self, tr: DiTransition) -> None:
        """Outage / restored / no-data SMS texts, built now so {time} is the moment of the change."""
        s = self.s
        t = self.notifier.fmt_time(_dt(tr.changed_at or tr.ts))
        dur = tr.duration_s
        tpl = {"outage": s.sms_di_off_template, "restored": s.sms_di_on_template,
               "nodata": s.sms_di_no_data_template}.get(tr.kind)
        if tpl:                               # own text from the variables (used for every language)
            from .notifier import render
            tr.sms_text = render(tpl, station=s.station_name, time=t,
                                 duration=advice.duration(dur) if dur is not None else "")
        elif tr.kind == "outage" and s.di_alarm == "overload":
            tr.sms_text = advice.di_overload_sms(station=s.station_name, time=t)
        elif tr.kind == "restored" and s.di_alarm == "overload":
            tr.sms_text = advice.di_overload_cleared_sms(station=s.station_name, time=t, duration_s=dur)
        elif tr.kind == "outage":
            tr.sms_text = advice.di_outage_sms(station=s.station_name, time=t)
        elif tr.kind == "restored":
            tr.sms_text = advice.di_restored_sms(station=s.station_name, time=t, duration_s=dur)
        elif tr.kind == "nodata":
            tr.sms_text = advice.di_no_data_sms(station=s.station_name, time=t)

    # ================================================================== background tasks
    async def _ticker(self) -> None:
        while True:
            await asyncio.sleep(1)
            try:
                if self.source == "simulator":
                    self.handle_reading(self.sim.reading_di() if self.di else self.sim.reading())
                self._queue_transition(self.engine.tick(time.time()))
            except Exception:
                log.exception("ticker error")

    async def _flush(self) -> None:
        if not self.buffer or self.store is None:
            return
        batch, self.buffer = self.buffer, []
        try:
            await asyncio.to_thread(self.store.insert_readings, batch)
            self.counters["stored"] += len(batch)
            self.db_error = None
        except Exception as e:
            self.counters["dbErrors"] += 1
            self.db_error = f"{type(e).__name__}: {e}"
            log.warning("could not store %d readings: %s", len(batch), e)

    async def _flusher(self) -> None:
        while True:
            await asyncio.sleep(0.5)
            await self._flush()

    async def _maintenance(self) -> None:
        last_retention = 0.0
        while True:
            try:
                keep = self.channel == "email" and self.s.email_recipients in ("latest", "recent")
                n = await asyncio.to_thread(self.store.delete_expired_subscribers, keep)
                if n:
                    log.info("deleted %d expired/unsubscribed phone numbers", n)
                if time.time() - last_retention > 3600:
                    last_retention = time.time()
                    n = await asyncio.to_thread(self.store.delete_old_readings, self.s.retention_days)
                    if n:
                        log.info("retention: deleted %d readings older than %g days", n, self.s.retention_days)
            except Exception as e:
                log.warning("maintenance failed: %s", e)
            await asyncio.sleep(60)

    async def _transition_worker(self) -> None:
        """Persist events in order; kick off SMS without blocking the next event."""
        while True:
            tr = await self.transitions.get()
            try:
                if isinstance(tr, DiTransition):
                    await self._persist_di_transition(tr)
                else:
                    await self._persist_transition(tr)
            except Exception:
                log.exception("could not persist transition %s", tr)

    async def _persist_transition(self, tr: Transition) -> None:
        ts = _dt(tr.ts)
        msg = tr.reason
        if tr.entered_red:
            msg = f"Power spike: {tr.power_w:,.0f} W" if tr.power_w is not None else "Power spike"
            if tr.usual_w is not None:
                msg += f" (usual {tr.usual_w:,.0f} W)"
        elif tr.left_red and tr.episode is not None and tr.to_state != alarm.GREY and tr.reason != "Reset by operator":
            ep = tr.episode
            msg = (f"Back to normal after {advice.duration((tr.dropped_ts or tr.ts) - ep.started_ts)}"
                   f" (peak {ep.peak_w:,.0f} W, {ep.extra_wh:,.0f} Wh extra)")
        kind = "incident" if tr.entered_red else "cleared" if tr.left_red else "display"
        eid = await asyncio.to_thread(self.store.insert_event, self.s.station_id, ts, tr.from_state,
                                      tr.to_state, msg, tr.peak_w if tr.left_red else
                                      (tr.power_w if tr.entered_red else None), kind=kind,
                                      trigger_at=_dt(tr.started_ts) if tr.entered_red and tr.started_ts else None,
                                      detected_at=datetime.now(timezone.utc) if tr.entered_red else None)
        log.info("status %s -> %s (%s)", tr.from_state, tr.to_state, msg)
        if tr.entered_red:
            self.red_event_id = eid
            self.alert_tasks[eid] = asyncio.create_task(self._alert(eid, tr.power_w or 0, ts, tr.usual_w, tr.sms_text))
        if tr.left_red:
            red_eid, self.red_event_id = self.red_event_id, None
            if red_eid is not None:
                if tr.peak_w is not None:
                    await asyncio.to_thread(self.store.update_event, red_eid, peak=tr.peak_w)
                ended = tr.dropped_ts or tr.ts
                dur = (ended - tr.episode.started_ts) if tr.episode is not None else None
                await asyncio.to_thread(self.store.end_event, red_eid, _dt(ended), dur)
                await self._push_event(red_eid)
            send = tr.sms_text and (tr.to_state == alarm.GREY or self.s.sms_on_recovery)
            if send and tr.from_state == alarm.RED and tr.reason != "Reset by operator":
                asyncio.create_task(self._recovery(red_eid, eid, tr.sms_text,
                                                   "lost" if tr.to_state == alarm.GREY else "recovery"))
        await self._push_event(eid)

    async def _persist_di_transition(self, tr: DiTransition) -> None:
        ts = _dt(tr.changed_at or tr.ts)
        overload = self.s.di_alarm == "overload"
        if tr.kind == "outage":
            msg = "Overload" if overload else "Supply lost"
        elif tr.kind == "restored":
            msg = ("Back to normal" if overload else "Supply restored") + \
                  (f" · {advice.duration(tr.duration_s)}" if tr.duration_s is not None else "")
        elif tr.kind == "nodata":
            msg = f"No data from gateway for {advice.duration(tr.ts - (tr.changed_at or tr.ts))}"
            ts = _dt(tr.ts)
        else:
            msg = "Normal" if overload and tr.reason == "Supplying electricity" else tr.reason
            if tr.to_state == alarm_di.GREY or tr.reason == "Data is back":
                ts = _dt(tr.ts)              # when data stopped / came back, not when the supply last changed
        kind = {"outage": "incident", "restored": "cleared", "nodata": "nodata"}.get(tr.kind, "display")
        eid = await asyncio.to_thread(self.store.insert_event, self.s.station_id, ts, tr.from_state,
                                      tr.to_state, msg, None, kind=kind,
                                      trigger_at=ts if kind == "incident" else None,
                                      detected_at=datetime.now(timezone.utc) if kind == "incident" else None)
        log.info("DI %s: %s -> %s (%s)", tr.kind, tr.from_state, tr.to_state, msg)
        if tr.kind == "outage":
            self.red_event_id = eid
            self.alert_tasks[eid] = asyncio.create_task(
                self._alert(eid, 0, ts, None, tr.sms_text,
                            preview_kind="overload" if self.s.di_alarm == "overload" else "outage"))
        elif tr.kind == "restored":
            red_eid, self.red_event_id = self.red_event_id, None
            if red_eid is not None:
                await asyncio.to_thread(self.store.end_event, red_eid, ts, tr.duration_s)
                await self._push_event(red_eid)
            if self.s.sms_on_recovery and tr.sms_text:
                asyncio.create_task(self._recovery(red_eid, eid, tr.sms_text,
                                                   "normal" if self.s.di_alarm == "overload" else "restored"))
        elif tr.kind == "nodata" and tr.sms_text:
            asyncio.create_task(self._no_data_sms(eid, tr.sms_text))
        elif tr.reason == "Reset by operator":
            if self.red_event_id is not None:            # close the open incident
                await asyncio.to_thread(self.store.end_event, self.red_event_id, ts, None)
                await self._push_event(self.red_event_id)
            self.red_event_id = None
        await self._save_di_state()
        await self._push_event(eid)

    async def _no_data_sms(self, eid: int, texts) -> None:
        try:
            n = await self.notifier.send_to_all(texts, "nodata", eid)
            self._preview("nodata", texts)
            await asyncio.to_thread(self.store.update_event, eid, sms_sent=n)
            await self._push_event(eid)
        except Exception:
            log.exception("no-data SMS failed")

    async def _push_event(self, eid: int) -> None:
        e = await asyncio.to_thread(self.store.get_event, eid)
        if e:
            self.broadcast("event", event_out(e))

    # ------------------------------------------------------------------ on-screen SMS preview
    def preview_enabled(self) -> bool:
        """SMS_PREVIEW=auto shows the texts on screen while no real provider is set up (console)."""
        mode = self.s.sms_preview
        if mode in ("true", "1", "yes", "on"):
            return True
        if mode != "auto":
            return False
        # auto: while nothing really goes out (console, or email without RESEND_API_KEY)
        return self.notifier.provider.name == "console" or not self.notifier.provider.configured()[0]

    def _preview(self, kind: str, texts) -> None:
        if not self.preview_enabled():
            return
        f = self.notifier.last_fanout or {}
        shown = {"en": texts} if isinstance(texts, str) else {k: v for k, v in texts.items() if k in ("en", "hy")}
        self.last_sms_preview = {"kind": kind, "ts": iso(datetime.now(timezone.utc)), "texts": shown,
                                 "targets": f.get("targets", 0), "sent": f.get("sent", 0),
                                 "provider": self.notifier.provider.name, "smsEnabled": self.s.sms_enabled,
                                 "channel": self.channel,
                                 "providerReady": bool(self.notifier.provider.configured()[0])}
        self.broadcast("sms", self.last_sms_preview)

    async def _recovery(self, red_eid: int | None, eid: int, text, kind: str = "recovery") -> None:
        try:
            task = self.alert_tasks.pop(red_eid, None) if red_eid is not None else None
            if task is not None:
                await asyncio.wait({task}, timeout=60)     # the alert must be out before "back to normal"
            n = await self.notifier.recovery(red_eid, text, eid)
            self._preview(kind, text)
            if n:
                await asyncio.to_thread(self.store.update_event, eid, sms_sent=n)
                await self._push_event(eid)
                log.info("back-to-normal SMS delivered to provider for %d numbers", n)
        except Exception:
            log.exception("recovery SMS failed")

    async def _alert(self, eid: int, power: float, ts: datetime, usual: float | None = None,
                     text=None, preview_kind: str = "alert") -> None:
        try:
            n = await self.notifier.alert(power, eid, ts, usual, text)
            if n:
                await asyncio.to_thread(self.store.set_notified, eid, datetime.now(timezone.utc))
            self._preview(preview_kind, text or self.notifier.alert_text(power, ts, usual))
            await asyncio.to_thread(self.store.update_event, eid, sms_sent=n)
            await self._push_event(eid)
            log.info("overload SMS delivered to provider for %d numbers", n)
        except Exception:
            log.exception("SMS fan-out failed")

    # ================================================================== SSE
    def add_client(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=500)
        self.clients.add(q)
        return q

    def remove_client(self, q: asyncio.Queue) -> None:
        self.clients.discard(q)

    def broadcast(self, kind: str, data: dict) -> None:
        for q in list(self.clients):
            try:
                q.put_nowait((kind, data))
            except asyncio.QueueFull:          # a stuck browser must not slow everyone else down
                self.clients.discard(q)

    # ================================================================== views
    def status_payload(self) -> dict:
        e = self.engine
        if self.di:
            words = alarm_di.TEXT_OVERLOAD if self.s.di_alarm == "overload" else alarm_di.TEXT
            return {"signal": "di", "diAlarm": self.s.di_alarm, "status": e.state, "text": words[e.state],
                    "inputOn": None if self.last_reading is None else self.last_reading.get("supplyOn"),
                    "since": iso(_dt(e.since)) if e.since else None, "source": self.source,
                    "supplyOn": e.supply_on, "lastValue": e.last_value,
                    "confirmedSince": iso(_dt(e.confirmed_since)) if e.confirmed_since else None,
                    "bridgeOnline": self.bridge_online, "peakW": None,
                    "holds": {"offS": self.s.di_off_hold_s, "onS": self.s.di_on_hold_s}}
        return {"signal": "power", "status": e.state, "text": alarm.TEXT[e.state],
                "since": iso(_dt(e.since)) if e.since else None, "source": self.source,
                "peakW": e.peak_w if e.state == alarm.RED else None}

    def station(self) -> dict:
        return {"id": self.s.station_id, "name": self.s.station_name, "lat": self.s.lat, "lng": self.s.lng}

    async def state(self) -> dict:
        return {"station": self.station(), **self.status_payload(), "lastReading": self.last_reading,
                "thresholds": self.thresholds_public(),
                "mqttConnected": bool(self.mqtt and self.mqtt.connected),
                "smsEnabled": self.s.sms_enabled, "staleAfterS": self.s.stale_after_s,
                "joinUrl": self.join_url(), "serverTime": iso(datetime.now(timezone.utc)), "alertChannel": self.channel,
                "timeZone": self.s.tz,
                "smsPreview": self.last_sms_preview if self.preview_enabled() else None}

    def join_url(self) -> str:
        return f"{self.s.public_base_url}/demo/join" if self.s.public_base_url else "/demo/join"

    async def history(self, seconds: float) -> list[dict]:
        seconds = max(1, min(3600, seconds))
        await self._flush()
        rows = await asyncio.to_thread(self.store.history, self.s.station_id, seconds)
        return downsample([reading_out(r) for r in rows])

    async def events(self, limit: int) -> list[dict]:
        rows = await asyncio.to_thread(self.store.events, self.s.station_id, max(1, min(100, limit)))
        return [event_out(e) for e in rows]

    async def diag(self) -> dict:
        now = time.time()
        try:
            if self.notifier and self.channel == "email" and self.s.email_recipients in ("latest", "recent"):
                current = await self.notifier.current_email_recipients()
                subs = len(current)
                stored = await asyncio.to_thread(self.store.count_email_subscribers)
                self._email_diag = {"recipients": self.s.email_recipients, "storedAddresses": stored,
                                    "currentRecipients": [mask_address(r["email"]) for r in current],
                                    "currentRecipient": mask_address(current[-1]["email"]) if current else None}
                if self.s.email_recipients == "recent":
                    self._email_diag["recentMinutes"] = self.s.email_recent_minutes
            else:
                subs = await asyncio.to_thread(self.store.count_active_email_subscribers if self.channel == "email"
                                               else self.store.count_active_subscribers)
                self._email_diag = None
            db_ok = True
        except Exception as e:
            subs, db_ok = None, False
            self.db_error = str(e)
        return {
            "ok": db_ok and (self.source == "simulator" or bool(self.mqtt and self.mqtt.connected)),
            "status": self.engine.state, "source": self.source,
            "mqttConnected": bool(self.mqtt and self.mqtt.connected),
            "lastMessageAgeS": round(now - self.last_reading_at, 1) if self.last_reading_at else None,
            "mqtt": self.mqtt.diag() if self.mqtt else {"configured": False},
            "payloadFormat": self.s.payload_format, "counters": dict(self.counters),
            "sms": self.notifier.status(), "subscriberCount": subs,
            "db": {"kind": self.store.kind, "ok": db_ok, "lastError": self.db_error},
            "sseClients": len(self.clients), "uptimeS": round(now - self.started_at),
            "simulator": {"hairDryer": self.sim.hair_dryer, "level": self.sim.level, "light": self.sim.light,
                          "plugged": dict(self.sim.state)},
            "thresholds": self.thresholds_public(),
            "adminLog": list(self.admin_log)[-15:][::-1],
            "signal": "di" if self.di else "power",
            "email": getattr(self, "_email_diag", None),
            "di": self._di_diag(now) if self.di else None,
        }

    def _di_diag(self, now: float) -> dict:
        e = self.engine
        return {"bridgeOnline": self.bridge_online, "diAlarm": self.s.di_alarm,
                "bridgeStatusAgeS": round(now - self.bridge_status_at, 1) if self.bridge_status_at else None,
                "lastDi1": (None if self.last_reading is None or self.last_reading.get("supplyOn") is None
                            else int(self.last_reading["supplyOn"])),
                "state": e.state, "supplyOn": e.supply_on,
                "since": iso(_dt(e.confirmed_since)) if e.confirmed_since else None,
                "lastSeq": self.last_seq, "seqGaps": self.seq_gaps, "bridgeRestarts": self.bridge_restarts,
                "simulatorSupplyOn": self.sim.supply_on,
                "holds": {"offS": self.s.di_off_hold_s, "onS": self.s.di_on_hold_s},
                "statusTopic": self.s.status_topic}

    # ================================================================== admin actions
    def audit(self, action: str, detail: str = "") -> None:
        log.info("ADMIN %s %s", action, detail)
        self.admin_log.append({"ts": iso(datetime.now(timezone.utc)), "action": action, "detail": detail})

    def set_source(self, source: str) -> None:
        self.source = source
        self.audit("source", source)
        self.broadcast("status", self.status_payload())
        self.broadcast("sim", self.sim_state())

    def simulate(self, hair_dryer: bool | None, level: str, light: bool | None = None) -> None:
        parts = []
        if hair_dryer is not None:
            self.sim.set_hair_dryer(hair_dryer, level)
            parts.append(f"hairDryer={hair_dryer} level={level}")
        if light is not None:
            self.sim.set_light(light)
            parts.append(f"light={light}")
        self.audit("simulate", " ".join(parts))
        self.broadcast("sim", self.sim_state())

    def set_appliance(self, appliance_id: str, mode: str) -> None:
        self.sim.set_appliance(appliance_id, mode)          # ValueError on unknown id / mode
        self.audit("socket", f"{appliance_id}={mode}")
        self.broadcast("sim", self.sim_state())

    def unplug_all(self) -> None:
        self.sim.all_off()
        self.audit("socket", "all off")
        self.broadcast("sim", self.sim_state())

    def sim_state(self) -> dict:
        return {"source": self.source, "signal": "di" if self.di else "power", "supplyOn": self.sim.supply_on,
                "diAlarm": self.s.di_alarm,
                "appliances": self.sim.appliances(), "nominalW": round(self.sim.nominal_w(), 1)}

    def set_supply(self, on: bool) -> None:
        """DI-mode simulator: the virtual switch (electricity on / off)."""
        self.sim.supply_on = bool(on)
        self.audit("supply", "ON" if on else "OFF")
        self.broadcast("sim", self.sim_state())

    def set_thresholds(self, **kw) -> dict:
        t = self.s.thresholds
        mapping = {"warnW": "warn_w", "alarmW": "alarm_w", "holdS": "hold_s", "clearS": "clear_s",
                   "clearW": "clear_w", "minAlarmW": "min_alarm_w", "baselineMultiplier": "baseline_multiplier",
                   "baselineWindowS": "baseline_window_s"}
        di_mapping = {"diOffHoldS": "di_off_hold_s", "diOnHoldS": "di_on_hold_s"}
        changed = {}
        for k, v in kw.items():
            if v is None:
                continue
            if k in mapping:
                setattr(t, mapping[k], float(v))
            elif k in di_mapping:
                setattr(self.s, di_mapping[k], float(v))
            else:
                continue
            changed[k] = float(v)
        self.audit("thresholds", ", ".join(f"{k}={v:g}" for k, v in changed.items()))
        out = self.thresholds_public()
        self.broadcast("thresholds", out)
        return out

    def thresholds_public(self) -> dict:
        return {**self.s.thresholds.public(), "diOffHoldS": self.s.di_off_hold_s, "diOnHoldS": self.s.di_on_hold_s}

    def reset(self) -> None:
        self.audit("reset")
        if self.engine.state == alarm.RED or self.di:
            self.red_event_id = None
        tr = self.engine.reset(time.time())
        if self.last_reading_at is None or time.time() - self.last_reading_at > self.s.stale_after_s:
            self.engine.last_received = time.time()   # give the data a fresh stale window after a reset
        self._queue_transition(tr)

    # ================================================================== acknowledge + analytics
    async def ack(self, name: str) -> dict:
        """Operator taps "I'm on it": acknowledge the incident that is going on right now.
        Once the station is back to normal there is nothing left to take on (409 incident_ended)."""
        name = " ".join((name or "").split())[:40] or "Operator"
        e = await asyncio.to_thread(self.store.latest_incident, self.s.station_id)
        if not e:
            raise LookupError("no_incident")
        if e.get("ack_at"):
            raise LookupError("already_acknowledged")
        now = datetime.now(timezone.utc)
        if e.get("ended_at"):
            raise LookupError("incident_ended")
        await asyncio.to_thread(self.store.ack_event, e["id"], name, now)
        self.audit("ack", f"{name} acknowledged incident {e['id']}")
        e = await asyncio.to_thread(self.store.get_event, e["id"])
        out = event_out(e)
        self.broadcast("event", out)
        return out

    async def latest_incident(self) -> dict | None:
        e = await asyncio.to_thread(self.store.latest_incident, self.s.station_id)
        return event_out(e) if e else None

    async def analytics(self, start: datetime, end: datetime) -> dict:
        await self._flush()
        sid = self.s.station_id
        events = await asyncio.to_thread(self.store.events_between, sid, start, end)
        before = await asyncio.to_thread(self.store.last_event_before, sid, start)
        incidents = await asyncio.to_thread(self.store.incidents_between, sid, start, end)
        res = analytics.compute(events=events, before=before, incidents=incidents, start=start, end=end)
        for r in res["incidents"]:
            r["recipients"] = await self._recipients(r["id"])
            r["notSentReason"] = None if r["notified"] else await self._not_sent_reason(r["id"])
        res["cooldownS"] = self.s.sms_cooldown_s
        return res

    async def _not_sent_reason(self, event_id: int) -> str:
        """Why an incident alerted nobody, from the send log: cooldown (the same people were alerted
        moments before), daily_cap, hourly_cap, failed, disabled, or no_recipients (nobody to send to)."""
        rows = await asyncio.to_thread(self.store.alert_skip_reasons, event_id)
        if not rows:
            return "no_recipients"
        errs = [(r["error"] or "", r["status"]) for r in rows]
        for code, test in (("cooldown", lambda e, st: e == "cooldown"),
                           ("daily_cap", lambda e, st: "daily cap" in e),
                           ("hourly_cap", lambda e, st: "hourly cap" in e),
                           ("disabled", lambda e, st: "SMS_ENABLED" in e)):
            if any(test(e, st) for e, st in errs):
                return code
        return "failed"

    async def _recipients(self, event_id: int) -> list[str]:
        """Who got the alert for an incident, masked (a•••@x.am / +374 •• ••• 456)."""
        rows = await asyncio.to_thread(self.store.sms_recipients, event_id)
        if not rows:
            return []
        out = []
        team = {phone_hash(a): a for a in self.notifier._team()}
        for r in rows:
            addr = None
            if r["subscriber_id"] is not None:
                addr = await asyncio.to_thread(self.store.subscriber_address, r["subscriber_id"], self.channel)
            elif r["phone_hash"] in team:
                addr = team[r["phone_hash"]]
            out.append(mask_address(addr) if addr else "(deleted sign-up)")
        return out

    # ================================================================== subscribers
    @property
    def channel(self) -> str:
        return self.s.alert_channel if self.s.alert_channel in ("sms", "email") else "sms"

    async def subscribe(self, contact_raw: str, lang: str) -> dict:
        """Sign-up from /demo/join: an email address (ALERT_CHANNEL=email) or a phone number (sms)."""
        lang = lang if lang in ("en", "hy") else "en"
        if self.channel == "email":
            email = normalize_email(contact_raw)
            if not email:
                raise ValueError("invalid_email")
            row, created = await asyncio.to_thread(self.store.upsert_email_subscriber, email, lang,
                                                   self.s.subscriber_ttl_hours, secrets.token_urlsafe(16))
            res = await self.notifier.welcome(row)
            if not res.ok:
                self.welcome_failed += 1
            return {"ok": True, "channel": "email", "created": created, "masked": mask_address(email),
                    "expiresAt": iso(row["expires_at"]), "welcomeSent": res.ok,
                    "welcomeError": None if res.ok else "welcome_failed"}
        phone = normalize_phone(contact_raw)
        if not phone:
            raise ValueError("invalid_phone")
        row, created = await asyncio.to_thread(self.store.upsert_subscriber, phone, lang,
                                               self.s.subscriber_ttl_hours, secrets.token_urlsafe(16))
        res = await self.notifier.welcome(row)
        if not res.ok:
            self.welcome_failed += 1
        return {"ok": True, "channel": "sms", "created": created, "masked": mask_phone(phone),
                "expiresAt": iso(row["expires_at"]), "welcomeSent": res.ok,
                "welcomeError": None if res.ok else "welcome_failed"}
