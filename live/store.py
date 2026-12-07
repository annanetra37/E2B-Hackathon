"""
Storage (ING-4, §5.3): readings, events, demo_subscribers, sms_log.

Postgres when DATABASE_URL is set (Railway: ${{Postgres.DATABASE_URL}}), otherwise a
SQLite file (local development, or Railway without Postgres). The SQL is shared; the
only differences are the DDL and the placeholder style, handled here.

All methods are blocking; the service calls them through asyncio.to_thread.
Timestamps go in and come out as aware UTC datetimes.
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from typing import Any

from .parser import iso

log = logging.getLogger("live.store")

PG_SCHEMA = """
CREATE TABLE IF NOT EXISTS readings (
  id BIGSERIAL PRIMARY KEY, station_id TEXT NOT NULL, ts TIMESTAMPTZ NOT NULL,
  received_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  voltage_v REAL, current_a REAL, power_w REAL, pf REAL, freq_hz REAL,
  energy_kwh DOUBLE PRECISION, late BOOLEAN DEFAULT false,
  source TEXT DEFAULT 'live', raw JSONB);
CREATE INDEX IF NOT EXISTS readings_station_ts ON readings (station_id, ts DESC);
CREATE TABLE IF NOT EXISTS events (
  id BIGSERIAL PRIMARY KEY, station_id TEXT NOT NULL, ts TIMESTAMPTZ NOT NULL,
  from_state TEXT, to_state TEXT, peak_power_w REAL, message TEXT, sms_sent INT DEFAULT 0);
CREATE INDEX IF NOT EXISTS events_station_ts ON events (station_id, ts DESC);
CREATE TABLE IF NOT EXISTS demo_subscribers (
  id BIGSERIAL PRIMARY KEY, phone_e164 TEXT UNIQUE NOT NULL, lang TEXT DEFAULT 'en',
  consent_at TIMESTAMPTZ NOT NULL, expires_at TIMESTAMPTZ NOT NULL,
  unsubscribe_token TEXT UNIQUE NOT NULL, sms_count INT DEFAULT 0,
  last_sms_at TIMESTAMPTZ, unsubscribed_at TIMESTAMPTZ);
CREATE TABLE IF NOT EXISTS sms_log (
  id BIGSERIAL PRIMARY KEY, subscriber_id BIGINT, event_id BIGINT, provider TEXT,
  status TEXT, provider_msg_id TEXT, error TEXT, ts TIMESTAMPTZ DEFAULT now());
ALTER TABLE sms_log ADD COLUMN IF NOT EXISTS phone_hash TEXT;
ALTER TABLE sms_log ADD COLUMN IF NOT EXISTS kind TEXT;
CREATE INDEX IF NOT EXISTS sms_log_phone_ts ON sms_log (phone_hash, ts);
CREATE INDEX IF NOT EXISTS sms_log_ts ON sms_log (ts);
"""

SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS readings (
  id INTEGER PRIMARY KEY AUTOINCREMENT, station_id TEXT NOT NULL, ts TEXT NOT NULL,
  received_at TEXT NOT NULL, voltage_v REAL, current_a REAL, power_w REAL, pf REAL, freq_hz REAL,
  energy_kwh REAL, late INTEGER DEFAULT 0, source TEXT DEFAULT 'live', raw TEXT);
CREATE INDEX IF NOT EXISTS readings_station_ts ON readings (station_id, ts DESC);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, station_id TEXT NOT NULL, ts TEXT NOT NULL,
  from_state TEXT, to_state TEXT, peak_power_w REAL, message TEXT, sms_sent INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS events_station_ts ON events (station_id, ts DESC);
CREATE TABLE IF NOT EXISTS demo_subscribers (
  id INTEGER PRIMARY KEY AUTOINCREMENT, phone_e164 TEXT UNIQUE NOT NULL, lang TEXT DEFAULT 'en',
  consent_at TEXT NOT NULL, expires_at TEXT NOT NULL, unsubscribe_token TEXT UNIQUE NOT NULL,
  sms_count INTEGER DEFAULT 0, last_sms_at TEXT, unsubscribed_at TEXT);
CREATE TABLE IF NOT EXISTS sms_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, subscriber_id INTEGER, event_id INTEGER, provider TEXT,
  status TEXT, provider_msg_id TEXT, error TEXT, ts TEXT, phone_hash TEXT, kind TEXT);
CREATE INDEX IF NOT EXISTS sms_log_phone_ts ON sms_log (phone_hash, ts);
CREATE INDEX IF NOT EXISTS sms_log_ts ON sms_log (ts);
"""

TS_COLS = {"trigger_at", "detected_at", "notified_at", "ack_at", "ts", "received_at", "consent_at", "expires_at", "last_sms_at", "last_sent_at", "unsubscribed_at", "ended_at",
           "since", "outage_started", "updated_at"}

# Columns and tables added after the first release (DI mode). Applied on start-up on both engines.
EXTRA_COLUMNS = [("readings", "di", "SMALLINT", "INTEGER"),
                 ("events", "ended_at", "TIMESTAMPTZ", "TEXT"),
                 ("events", "duration_s", "REAL", "REAL"),
                 # pitch features: incident kind, timing (switch -> screen -> alert) and acknowledgement
                 ("events", "kind", "TEXT", "TEXT"),
                 ("events", "trigger_at", "TIMESTAMPTZ", "TEXT"),
                 ("events", "detected_at", "TIMESTAMPTZ", "TEXT"),
                 ("events", "notified_at", "TIMESTAMPTZ", "TEXT"),
                 ("events", "ack_by", "TEXT", "TEXT"),
                 ("events", "ack_at", "TIMESTAMPTZ", "TEXT")]
EVENT_COLS = "id, ts, from_state, to_state, peak_power_w, message, sms_sent, ended_at, duration_s, kind, trigger_at, detected_at, notified_at, ack_by, ack_at"
EMAIL_TABLE = {   # ALERT_CHANNEL=email: visitors sign up with an address instead of a phone number
    "postgres": "CREATE TABLE IF NOT EXISTS email_subscribers (id BIGSERIAL PRIMARY KEY, email TEXT UNIQUE NOT NULL,"
                " lang TEXT DEFAULT 'en', consent_at TIMESTAMPTZ NOT NULL, expires_at TIMESTAMPTZ NOT NULL,"
                " unsubscribe_token TEXT UNIQUE NOT NULL, sent_count INT DEFAULT 0, last_sent_at TIMESTAMPTZ,"
                " unsubscribed_at TIMESTAMPTZ)",
    "sqlite": "CREATE TABLE IF NOT EXISTS email_subscribers (id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT UNIQUE"
              " NOT NULL, lang TEXT DEFAULT 'en', consent_at TEXT NOT NULL, expires_at TEXT NOT NULL,"
              " unsubscribe_token TEXT UNIQUE NOT NULL, sent_count INTEGER DEFAULT 0, last_sent_at TEXT,"
              " unsubscribed_at TEXT)",
}
STATE_TABLE = {
    "postgres": "CREATE TABLE IF NOT EXISTS station_state (station_id TEXT PRIMARY KEY, confirmed TEXT,"
                " since TIMESTAMPTZ, outage_started TIMESTAMPTZ, outage_event_id BIGINT, updated_at TIMESTAMPTZ)",
    "sqlite": "CREATE TABLE IF NOT EXISTS station_state (station_id TEXT PRIMARY KEY, confirmed TEXT,"
              " since TEXT, outage_started TEXT, outage_event_id INTEGER, updated_at TEXT)",
}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _from_db(v: Any) -> datetime | None:
    if v is None or isinstance(v, datetime):
        return v.astimezone(timezone.utc) if isinstance(v, datetime) else None
    s = str(v).replace("Z", "+00:00")
    dt = datetime.fromisoformat(s)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


class Store:
    def __init__(self, database_url: str = "", sqlite_path: str = "data/live.db"):
        self.lock = threading.Lock()
        url = database_url.strip()
        if url.startswith(("postgres://", "postgresql://")):
            import psycopg                       # only needed with Postgres
            self.kind = "postgres"
            self._url = url
            self.conn = psycopg.connect(url, autocommit=True)
        else:
            self.kind = "sqlite"
            self._url = ""
            if sqlite_path != ":memory:":
                os.makedirs(os.path.dirname(os.path.abspath(sqlite_path)), exist_ok=True)
            self.conn = sqlite3.connect(sqlite_path, check_same_thread=False, isolation_level=None, timeout=10)
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.row_factory = sqlite3.Row
        self.migrate()

    # ------------------------------------------------------------------ low level
    def _p(self, v: Any) -> Any:
        if isinstance(v, datetime):
            return v if self.kind == "postgres" else iso(v)
        if isinstance(v, bool) and self.kind == "sqlite":
            return int(v)
        return v

    def _sql(self, sql: str) -> str:
        return sql.replace("?", "%s") if self.kind == "postgres" else sql

    def _reconnect(self) -> None:
        if self.kind == "postgres":
            import psycopg
            try:
                self.conn.close()
            except Exception:
                pass
            self.conn = psycopg.connect(self._url, autocommit=True)

    def execute(self, sql: str, params: tuple = (), fetch: str | None = None) -> Any:
        params = tuple(self._p(p) for p in params)
        with self.lock:
            for attempt in (1, 2):
                try:
                    cur = self.conn.cursor()
                    cur.execute(self._sql(sql), params)
                    if fetch == "all":
                        return self._rows(cur, cur.fetchall())
                    if fetch == "one":
                        row = cur.fetchone()
                        return self._rows(cur, [row])[0] if row is not None else None
                    return cur.rowcount
                except Exception as e:
                    if self.kind == "postgres" and attempt == 1 and "closed" in str(e).lower():
                        self._reconnect()
                        continue
                    raise

    def executemany(self, sql: str, rows: list[tuple]) -> None:
        if not rows:
            return
        rows = [tuple(self._p(p) for p in r) for r in rows]
        with self.lock:
            cur = self.conn.cursor()
            cur.executemany(self._sql(sql), rows)

    def _rows(self, cur, rows) -> list[dict]:
        cols = [d[0] for d in cur.description]
        out = []
        for r in rows:
            d = dict(zip(cols, tuple(r)))
            for c in TS_COLS & d.keys():
                d[c] = _from_db(d[c])
            if "late" in d and d["late"] is not None:
                d["late"] = bool(d["late"])
            out.append(d)
        return out

    def migrate(self) -> None:
        schema = PG_SCHEMA if self.kind == "postgres" else SQLITE_SCHEMA
        with self.lock:
            cur = self.conn.cursor()
            for stmt in (s.strip() for s in schema.split(";")):
                if stmt:
                    cur.execute(stmt)
            cur.execute(STATE_TABLE[self.kind])
            cur.execute(EMAIL_TABLE[self.kind])
            for table, col, pg_type, lite_type in EXTRA_COLUMNS:
                if self.kind == "postgres":
                    cur.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {col} {pg_type}")
                else:
                    have = {r[1] for r in cur.execute(f"PRAGMA table_info({table})").fetchall()}
                    if col not in have:
                        cur.execute(f"ALTER TABLE {table} ADD COLUMN {col} {lite_type}")

    def ping(self) -> bool:
        try:
            self.execute("SELECT 1", fetch="one")
            return True
        except Exception:
            return False

    # ------------------------------------------------------------------ readings
    def insert_readings(self, readings: list[dict]) -> None:
        self.executemany(
            "INSERT INTO readings (station_id, ts, received_at, voltage_v, current_a, power_w, pf, freq_hz,"
            " energy_kwh, late, source, raw, di) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [(r["stationId"], _from_db(r["ts"]), _from_db(r["receivedAt"]), r.get("voltageV"), r.get("currentA"),
              r.get("powerW"), r.get("pf"), r.get("freqHz"), r.get("energyKwh"), bool(r.get("late")),
              r.get("source", "live"), json.dumps(r.get("raw")) if r.get("raw") is not None else None,
              None if r.get("supplyOn") is None else int(bool(r.get("supplyOn"))))
             for r in readings])

    def history(self, station_id: str, seconds: float) -> list[dict]:
        since = utcnow() - timedelta(seconds=seconds)
        return self.execute(
            "SELECT ts, voltage_v, current_a, power_w, pf, freq_hz, energy_kwh, late, source, di FROM readings"
            " WHERE station_id=? AND ts>=? ORDER BY ts", (station_id, since), fetch="all")

    def last_reading(self, station_id: str) -> dict | None:
        return self.execute(
            "SELECT ts, received_at, voltage_v, current_a, power_w, pf, freq_hz, energy_kwh, late, source, di"
            " FROM readings WHERE station_id=? AND late=? ORDER BY ts DESC LIMIT 1",
            (station_id, False), fetch="one")

    def delete_old_readings(self, days: float) -> int:
        return self.execute("DELETE FROM readings WHERE ts < ?", (utcnow() - timedelta(days=days),))

    # ------------------------------------------------------------------ events
    def insert_event(self, station_id: str, ts: datetime, from_state: str, to_state: str,
                     message: str, peak: float | None = None, *, kind: str | None = None,
                     trigger_at: datetime | None = None, detected_at: datetime | None = None) -> int:
        """kind: incident (alarm starts) | cleared (alarm ends) | display (data back / grey / first state) | nodata.
        trigger_at = when the input really changed, detected_at = when the alarm reached the screens."""
        row = self.execute(
            "INSERT INTO events (station_id, ts, from_state, to_state, peak_power_w, message, sms_sent, kind,"
            " trigger_at, detected_at) VALUES (?,?,?,?,?,?,0,?,?,?) RETURNING id",
            (station_id, ts, from_state, to_state, peak, message, kind, trigger_at, detected_at), fetch="one")
        return int(row["id"])

    def set_notified(self, event_id: int, at: datetime) -> None:
        self.execute("UPDATE events SET notified_at=? WHERE id=? AND notified_at IS NULL", (at, event_id))

    def ack_event(self, event_id: int, name: str, at: datetime) -> bool:
        return self.execute("UPDATE events SET ack_by=?, ack_at=? WHERE id=? AND ack_at IS NULL",
                            (name, at, event_id)) > 0

    def latest_incident(self, station_id: str) -> dict | None:
        return self.execute(f"SELECT {EVENT_COLS} FROM events WHERE station_id=? AND kind=?"
                            " ORDER BY ts DESC, id DESC LIMIT 1", (station_id, "incident"), fetch="one")

    def events_between(self, station_id: str, start: datetime, end: datetime) -> list[dict]:
        return self.execute(f"SELECT {EVENT_COLS} FROM events WHERE station_id=? AND ts>=? AND ts<=?"
                            " ORDER BY ts, id", (station_id, start, end), fetch="all")

    def last_event_before(self, station_id: str, t: datetime) -> dict | None:
        return self.execute(f"SELECT {EVENT_COLS} FROM events WHERE station_id=? AND ts<?"
                            " ORDER BY ts DESC, id DESC LIMIT 1", (station_id, t), fetch="one")

    def incidents_between(self, station_id: str, start: datetime, end: datetime) -> list[dict]:
        """Incidents that overlap [start, end] (started before the end, ended after the start or still open)."""
        return self.execute(f"SELECT {EVENT_COLS} FROM events WHERE station_id=? AND kind=? AND ts<=?"
                            " AND (ended_at IS NULL OR ended_at>=?) ORDER BY ts, id",
                            (station_id, "incident", end, start), fetch="all")

    def update_event(self, event_id: int, *, peak: float | None = None, sms_sent: int | None = None) -> None:
        if peak is not None:
            self.execute("UPDATE events SET peak_power_w=? WHERE id=?", (peak, event_id))
        if sms_sent is not None:
            self.execute("UPDATE events SET sms_sent=? WHERE id=?", (sms_sent, event_id))

    def events(self, station_id: str, limit: int = 10) -> list[dict]:
        return self.execute(
            "SELECT id, ts, from_state, to_state, peak_power_w, message, sms_sent, ended_at, duration_s, kind, trigger_at, detected_at, notified_at, ack_by, ack_at FROM events"
            " WHERE station_id=? ORDER BY ts DESC, id DESC LIMIT ?", (station_id, limit), fetch="all")

    def get_event(self, event_id: int) -> dict | None:
        return self.execute("SELECT id, ts, from_state, to_state, peak_power_w, message, sms_sent, ended_at, duration_s, kind, trigger_at, detected_at, notified_at, ack_by, ack_at FROM events"
                            " WHERE id=?", (event_id,), fetch="one")

    def end_event(self, event_id: int, ended_at: datetime, duration_s: float | None) -> None:
        self.execute("UPDATE events SET ended_at=?, duration_s=? WHERE id=?", (ended_at, duration_s, event_id))

    # ------------------------------------------------------------------ DI state (survives restarts)
    def load_state(self, station_id: str) -> dict | None:
        return self.execute("SELECT * FROM station_state WHERE station_id=?", (station_id,), fetch="one")

    def save_state(self, station_id: str, confirmed: str | None, since: datetime | None,
                   outage_started: datetime | None, outage_event_id: int | None) -> None:
        self.execute(
            "INSERT INTO station_state (station_id, confirmed, since, outage_started, outage_event_id, updated_at)"
            " VALUES (?,?,?,?,?,?) ON CONFLICT (station_id) DO UPDATE SET confirmed=excluded.confirmed,"
            " since=excluded.since, outage_started=excluded.outage_started,"
            " outage_event_id=excluded.outage_event_id, updated_at=excluded.updated_at",
            (station_id, confirmed, since, outage_started, outage_event_id, utcnow()))

    def sms_recipients(self, event_id: int) -> list[dict]:
        """Who got the alert SMS for an event (subscriber id and phone hash), from the SMS log."""
        return self.execute("SELECT DISTINCT subscriber_id, phone_hash FROM sms_log WHERE event_id=? AND"
                            " status='sent' AND kind='alert'", (event_id,), fetch="all")

    def alert_skip_reasons(self, event_id: int) -> list[dict]:
        """Alert attempts for an event that were not delivered (status skipped / failed) and why."""
        return self.execute("SELECT status, error FROM sms_log WHERE event_id=? AND kind='alert'"
                            " AND status IN ('skipped','failed')", (event_id,), fetch="all")

    # ------------------------------------------------------------------ subscribers
    def upsert_subscriber(self, phone: str, lang: str, ttl_hours: float, token: str) -> tuple[dict, bool]:
        """Create, or refresh consent + expiry for an existing number. Returns (row, created)."""
        now = utcnow()
        exp = now + timedelta(hours=ttl_hours)
        existing = self.execute("SELECT * FROM demo_subscribers WHERE phone_e164=?", (phone,), fetch="one")
        if existing:
            self.execute("UPDATE demo_subscribers SET lang=?, consent_at=?, expires_at=?, unsubscribed_at=NULL"
                         " WHERE id=?", (lang, now, exp, existing["id"]))
            row = self.execute("SELECT * FROM demo_subscribers WHERE id=?", (existing["id"],), fetch="one")
            return row, False
        row = self.execute(
            "INSERT INTO demo_subscribers (phone_e164, lang, consent_at, expires_at, unsubscribe_token)"
            " VALUES (?,?,?,?,?) RETURNING *", (phone, lang, now, exp, token), fetch="one")
        return row, True

    def active_subscribers(self) -> list[dict]:
        return self.execute("SELECT * FROM demo_subscribers WHERE unsubscribed_at IS NULL AND expires_at > ?",
                            (utcnow(),), fetch="all")

    def count_active_subscribers(self) -> int:
        row = self.execute("SELECT COUNT(*) AS n FROM demo_subscribers WHERE unsubscribed_at IS NULL"
                           " AND expires_at > ?", (utcnow(),), fetch="one")
        return int(row["n"])

    def unsubscribe(self, token: str) -> bool:
        """Works for phone and email sign-ups (the token is unique in each table)."""
        n = self.execute("UPDATE demo_subscribers SET unsubscribed_at=? WHERE unsubscribe_token=?"
                         " AND unsubscribed_at IS NULL", (utcnow(), token))
        n += self.execute("UPDATE email_subscribers SET unsubscribed_at=? WHERE unsubscribe_token=?"
                          " AND unsubscribed_at IS NULL", (utcnow(), token))
        return n > 0

    def mark_sms(self, subscriber_id: int) -> None:
        self.execute("UPDATE demo_subscribers SET sms_count=sms_count+1, last_sms_at=? WHERE id=?",
                     (utcnow(), subscriber_id))

    def delete_expired_subscribers(self, keep_emails: bool = False) -> int:
        """TTL job: numbers are deleted (not just hidden) after SUBSCRIBER_TTL_HOURS, and
        unsubscribed numbers are deleted right away. keep_emails=True (EMAIL_RECIPIENTS=latest)
        keeps every email sign-up in the database."""
        now = utcnow()
        n = self.execute("DELETE FROM demo_subscribers WHERE expires_at <= ? OR unsubscribed_at IS NOT NULL", (now,))
        if not keep_emails:
            n += self.execute("DELETE FROM email_subscribers WHERE expires_at <= ? OR unsubscribed_at IS NOT NULL",
                              (now,))
        return n

    def delete_all_subscribers(self) -> int:
        return self.execute("DELETE FROM demo_subscribers") + self.execute("DELETE FROM email_subscribers")

    # ------------------------------------------------------------------ email subscribers
    def upsert_email_subscriber(self, email: str, lang: str, ttl_hours: float, token: str) -> tuple[dict, bool]:
        now = utcnow()
        exp = now + timedelta(hours=ttl_hours)
        existing = self.execute("SELECT * FROM email_subscribers WHERE email=?", (email,), fetch="one")
        if existing:
            self.execute("UPDATE email_subscribers SET lang=?, consent_at=?, expires_at=?, unsubscribed_at=NULL"
                         " WHERE id=?", (lang, now, exp, existing["id"]))
            return self.execute("SELECT * FROM email_subscribers WHERE id=?", (existing["id"],), fetch="one"), False
        row = self.execute(
            "INSERT INTO email_subscribers (email, lang, consent_at, expires_at, unsubscribe_token)"
            " VALUES (?,?,?,?,?) RETURNING *", (email, lang, now, exp, token), fetch="one")
        return row, True

    def active_email_subscribers(self) -> list[dict]:
        return self.execute("SELECT * FROM email_subscribers WHERE unsubscribed_at IS NULL AND expires_at > ?",
                            (utcnow(),), fetch="all")

    def subscriber_address(self, subscriber_id: int, channel: str) -> str | None:
        if channel == "email":
            row = self.execute("SELECT email AS a FROM email_subscribers WHERE id=?", (subscriber_id,), fetch="one")
        else:
            row = self.execute("SELECT phone_e164 AS a FROM demo_subscribers WHERE id=?", (subscriber_id,), fetch="one")
        return row["a"] if row else None

    def latest_email_subscriber(self) -> dict | None:
        """The most recent sign-up (signing up again with an old address makes it the latest)."""
        return self.execute("SELECT * FROM email_subscribers ORDER BY consent_at DESC, id DESC LIMIT 1",
                            fetch="one")

    def recent_email_subscribers(self, since) -> list[dict]:
        """Still-subscribed addresses that signed up (or signed up again) at or after `since`."""
        return self.execute("SELECT * FROM email_subscribers WHERE unsubscribed_at IS NULL AND consent_at >= ?"
                            " ORDER BY consent_at, id", (since,), fetch="all")

    def subscribed_email_rows(self) -> list[dict]:
        """Every stored address that has not unsubscribed (any age)."""
        return self.execute("SELECT * FROM email_subscribers WHERE unsubscribed_at IS NULL", fetch="all")

    def count_email_subscribers(self) -> int:
        return int(self.execute("SELECT COUNT(*) AS n FROM email_subscribers", fetch="one")["n"])

    def count_active_email_subscribers(self) -> int:
        row = self.execute("SELECT COUNT(*) AS n FROM email_subscribers WHERE unsubscribed_at IS NULL"
                           " AND expires_at > ?", (utcnow(),), fetch="one")
        return int(row["n"])

    def mark_email(self, subscriber_id: int) -> None:
        self.execute("UPDATE email_subscribers SET sent_count=sent_count+1, last_sent_at=? WHERE id=?",
                     (utcnow(), subscriber_id))

    # ------------------------------------------------------------------ sms log
    def log_sms(self, *, subscriber_id: int | None, event_id: int | None, provider: str, status: str,
                provider_msg_id: str | None, error: str | None, phone_hash: str, kind: str) -> None:
        self.execute("INSERT INTO sms_log (subscriber_id, event_id, provider, status, provider_msg_id, error, ts,"
                     " phone_hash, kind) VALUES (?,?,?,?,?,?,?,?,?)",
                     (subscriber_id, event_id, provider, status, provider_msg_id, error, utcnow(), phone_hash, kind))

    def sms_sent_since(self, since: datetime, phone_hash: str | None = None) -> int:
        if phone_hash is None:
            row = self.execute("SELECT COUNT(*) AS n FROM sms_log WHERE status='sent' AND ts>=?", (since,), fetch="one")
        else:
            row = self.execute("SELECT COUNT(*) AS n FROM sms_log WHERE status='sent' AND ts>=? AND phone_hash=?",
                               (since, phone_hash), fetch="one")
        return int(row["n"])

    def last_sms_to(self, phone_hash: str, kind: str | None = None) -> datetime | None:
        if kind:
            row = self.execute("SELECT MAX(ts) AS t FROM sms_log WHERE status='sent' AND phone_hash=? AND kind=?",
                               (phone_hash, kind), fetch="one")
        else:
            row = self.execute("SELECT MAX(ts) AS t FROM sms_log WHERE status='sent' AND phone_hash=?",
                               (phone_hash,), fetch="one")
        return _from_db(row["t"]) if row and row["t"] else None

    def recent_sms(self, limit: int = 20) -> list[dict]:
        return self.execute("SELECT id, event_id, provider, status, error, ts, kind FROM sms_log"
                            " ORDER BY id DESC LIMIT ?", (limit,), fetch="all")

    def close(self) -> None:
        """Waits for a query running in another thread before closing: closing a SQLite connection
        under a running query crashes the process (seen as a segfault at app shutdown)."""
        with self.lock:
            try:
                self.conn.close()
            except Exception:
                pass
