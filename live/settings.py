"""
Live demo settings: everything comes from environment variables (Railway "Variables" tab).
Nothing that appears in the variable table of the developer-tasks doc (§12.3) is hard-coded.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo


def _bool(name: str, default: bool) -> bool:
    v = os.environ.get(name)
    if v is None or v.strip() == "":
        return default
    return v.strip().lower() in ("1", "true", "yes", "on")


def _float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "") or default)
    except ValueError:
        return default


def _int(name: str, default: int) -> int:
    try:
        return int(float(os.environ.get(name, "") or default))
    except ValueError:
        return default


LEGACY_STATION_NAMES = {"digitech substation", "yerevan demo mini-substation"}
STATION_NAME = "GreenTech Academy Substation"


def _email_recipients() -> str:
    v = _str("EMAIL_RECIPIENTS", "recent").lower()
    return v if v in ("recent", "latest", "all") else ("latest" if v in ("last", "newest") else "recent")


def _station_name() -> str:
    """DEMO_STATION_NAME, except the demo's earlier names (still set in some Railway projects)."""
    v = _str("DEMO_STATION_NAME", STATION_NAME)
    return STATION_NAME if not v or v.lower() in LEGACY_STATION_NAMES else v


def _alert_channel() -> str:
    """ALERT_CHANNEL, also accepted lowercase or with the common typo (Railway names are case-sensitive)."""
    for name in ("ALERT_CHANNEL", "alert_channel", "ALERT_CHANEL", "alert_chanel", "Alert_Channel"):
        v = os.environ.get(name)
        if v and v.strip():
            return v.strip().lower()
    return "sms"


def _str(name: str, default: str = "") -> str:
    v = os.environ.get(name)
    return default if v is None else v.strip()


@dataclass
class Thresholds:
    """Alarm thresholds. Read from env at boot; the admin page can override them in memory."""
    warn_w: float = 600
    alarm_w: float = 1000
    min_alarm_w: float = 50
    hold_s: float = 2
    clear_w: float = 400
    clear_s: float = 5
    baseline_window_s: float = 60
    baseline_multiplier: float = 3

    @classmethod
    def from_env(cls) -> "Thresholds":
        return cls(
            warn_w=_float("POWER_WARN_W", 600),
            alarm_w=_float("POWER_ALARM_W", 1000),
            min_alarm_w=_float("POWER_MIN_ALARM_W", 50),
            hold_s=_float("ALARM_HOLD_SECONDS", 2),
            clear_w=_float("ALARM_CLEAR_W", 400),
            clear_s=_float("ALARM_CLEAR_SECONDS", 5),
            baseline_window_s=_float("BASELINE_WINDOW_SECONDS", 60),
            baseline_multiplier=_float("BASELINE_MULTIPLIER", 3),
        )

    def public(self) -> dict:
        return {"warnW": self.warn_w, "alarmW": self.alarm_w, "minAlarmW": self.min_alarm_w,
                "holdS": self.hold_s, "clearW": self.clear_w, "clearS": self.clear_s,
                "baselineWindowS": self.baseline_window_s, "baselineMultiplier": self.baseline_multiplier}


@dataclass
class Settings:
    enabled: bool = False
    source: str = "live"                       # live | simulator
    station_id: str = "YVN-DEMO-01"
    station_name: str = "GreenTech Academy Substation"
    lat: float = 40.1777
    lng: float = 44.5126
    tz: str = "Asia/Yerevan"

    database_url: str = ""                     # postgres://... ; empty = SQLite file below
    sqlite_path: str = "data/live.db"

    mqtt_url: str = ""
    mqtt_username: str = ""
    mqtt_password: str = ""
    mqtt_client_id: str = "e2b-railway-ingestor"
    mqtt_topic: str = "#"
    payload_format: str = "fourfaith"          # fourfaith | generic_json
    fields: dict = field(default_factory=dict)
    device_time: bool = True                   # use the gateway's timestamp when present

    thresholds: Thresholds = field(default_factory=Thresholds)
    stale_after_s: float = 15
    late_after_s: float = 10

    # on/off (DI) mode: the gateway's digital input says whether the substation supplies electricity
    live_signal: str = "power"                 # power (energy meter) | di (on/off input via the DI bridge)
    field_di: str = "di1"
    di_alarm: str = "overload"                 # overload: input ON (lamp on) = overload | outage: input OFF = outage
    di_off_hold_s: float = 3                   # a 0 must last this long before it counts as an outage
    di_on_hold_s: float = 2                    # a 1 must last this long before "restored"
    status_topic: str = "e2b/demo/yvn-01/status"
    sms_di_off_template: str = ""              # empty = built-in English + Armenian texts
    sms_di_on_template: str = ""
    sms_di_no_data_template: str = ""
    sms_on_no_data: bool = False
    no_data_sms_after_s: float = 120
    retention_days: float = 7

    # how alerts reach people: sms (phone numbers, SMS_PROVIDER) or email (addresses, Resend API)
    alert_channel: str = "sms"
    resend_api_key: str = ""
    email_from: str = "GridBox Alerts <onboarding@resend.dev>"
    email_reply_to: str = ""
    email_always_notify: list = field(default_factory=list)
    # recent (default): everyone who signed up in the last EMAIL_RECENT_MINUTES (e.g. the whole jury);
    # if nobody did, the most recent sign-up | latest: only the most recent sign-up | all: every sign-up
    # from the last SUBSCRIBER_TTL_HOURS. recent and latest keep every address (none deleted after 24 h).
    email_recipients: str = "recent"
    email_recent_minutes: float = 30
    resend_url: str = "https://api.resend.com/emails"

    sms_enabled: bool = True
    sms_provider: str = "console"              # console | twilio | android_gateway
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_messaging_service_sid: str = ""
    twilio_from: str = ""
    smsgate_url: str = ""
    smsgate_username: str = ""
    smsgate_password: str = ""
    sms_template: str = "GridBox ALERT: Sudden power spike at {station}: {powerW} W (usual {usualW} W, limit {alarmW} W). {time}"
    sms_welcome_template: str = "Welcome to the GridBox live demo. Stop: {unsubUrl}"
    sms_recovery_template: str = "GridBox: {station} back to normal ({powerW} W). {time}"
    sms_on_recovery: bool = True
    sms_style: str = "tailored"                # tailored | template
    sms_lang: str = "per_user"                 # per_user (join-page choice) | both | en | hy
    sms_team_lang: str = "both"                # SMS_ALWAYS_NOTIFY numbers when sms_lang=per_user
    sms_preview: str = "auto"                  # show SMS texts on screen: auto (= while provider is console) | true | false
    circuit_rated_a: float = 16                # socket / breaker rating used in the advice
    tariff_per_kwh: float = 0                  # optional: show cost in the SMS (0 = off)
    tariff_currency: str = "AMD"
    sms_always_notify: list = field(default_factory=list)
    sms_cooldown_s: float = 60
    sms_max_per_number: int = 5
    sms_max_per_hour: int = 200
    subscriber_ttl_hours: float = 24

    public_base_url: str = ""
    admin_token: str = ""
    live_public: bool = True                   # /live, /demo/join reachable without DASHBOARD_PASSWORD

    @property
    def zone(self) -> ZoneInfo:
        try:
            return ZoneInfo(self.tz or "UTC")
        except Exception:
            return ZoneInfo("UTC")

    @classmethod
    def from_env(cls) -> "Settings":
        root_db = os.environ.get("GATEWAY_DB")
        default_sqlite = (os.path.join(os.path.dirname(root_db), "live.db") if root_db else "data/live.db")
        return cls(
            enabled=_bool("DEMO_ENABLED", False),
            source=_str("DEMO_SOURCE", "live").lower() or "live",
            station_id=_str("DEMO_STATION_ID", "YVN-DEMO-01"),
            station_name=_station_name(),
            lat=_float("DEMO_LAT", 40.1777),
            lng=_float("DEMO_LNG", 44.5126),
            tz=_str("TZ", "Asia/Yerevan") or "Asia/Yerevan",
            database_url=_str("DATABASE_URL"),
            sqlite_path=_str("LIVE_DB", default_sqlite),
            mqtt_url=_str("MQTT_URL"),
            mqtt_username=_str("MQTT_USERNAME"),
            mqtt_password=os.environ.get("MQTT_PASSWORD", ""),
            mqtt_client_id=_str("MQTT_CLIENT_ID", "e2b-railway-ingestor"),
            mqtt_topic=_str("MQTT_TOPIC", "#") or "#",
            payload_format=_str("PAYLOAD_FORMAT", "fourfaith").lower(),
            fields={
                "voltageV": _str("FIELD_VOLTAGE", "voltage"),
                "currentA": _str("FIELD_CURRENT", "current"),
                "powerW": _str("FIELD_POWER", "power"),
                "pf": _str("FIELD_PF", "pf"),
                "freqHz": _str("FIELD_FREQ", "freq"),
                "energyKwh": _str("FIELD_ENERGY", "energy"),
                "ts": _str("FIELD_TS", "ts"),
            },
            device_time=_bool("DEVICE_TIME", True),
            thresholds=Thresholds.from_env(),
            stale_after_s=_float("STALE_AFTER_SECONDS", 15),
            late_after_s=_float("LATE_AFTER_SECONDS", 10),
            live_signal="di" if _str("LIVE_SIGNAL", "power").lower() == "di" else "power",
            field_di=_str("FIELD_DI", "di1") or "di1",
            di_alarm="outage" if _str("DI_ALARM", "overload").lower() == "outage" else "overload",
            di_off_hold_s=_float("DI_OFF_HOLD_SECONDS", 3),
            di_on_hold_s=_float("DI_ON_HOLD_SECONDS", 2),
            status_topic=_str("STATUS_TOPIC", "e2b/demo/yvn-01/status"),
            sms_di_off_template=_str("SMS_DI_OFF_TEMPLATE"),
            sms_di_on_template=_str("SMS_DI_ON_TEMPLATE"),
            sms_di_no_data_template=_str("SMS_DI_NO_DATA_TEMPLATE"),
            sms_on_no_data=_bool("SMS_ON_NO_DATA", False),
            no_data_sms_after_s=_float("NO_DATA_SMS_AFTER_SECONDS", 120),
            retention_days=_float("READINGS_RETENTION_DAYS", 7),
            alert_channel="email" if _alert_channel() in ("email", "e-mail", "mail") else "sms",
            resend_api_key=os.environ.get("RESEND_API_KEY", "").strip(),
            email_from=_str("EMAIL_FROM", "GridBox Alerts <onboarding@resend.dev>") or "GridBox Alerts <onboarding@resend.dev>",
            email_reply_to=_str("EMAIL_REPLY_TO"),
            email_always_notify=[e.strip() for e in _str("EMAIL_ALWAYS_NOTIFY").split(",") if e.strip()],
            email_recipients=_email_recipients(),
            email_recent_minutes=max(1.0, _float("EMAIL_RECENT_MINUTES", 30)),
            sms_enabled=_bool("SMS_ENABLED", True),
            sms_provider=_str("SMS_PROVIDER", "console").lower(),
            twilio_account_sid=_str("TWILIO_ACCOUNT_SID"),
            twilio_auth_token=os.environ.get("TWILIO_AUTH_TOKEN", ""),
            twilio_messaging_service_sid=_str("TWILIO_MESSAGING_SERVICE_SID"),
            twilio_from=_str("TWILIO_FROM"),
            smsgate_url=_str("SMSGATE_URL").rstrip("/"),
            smsgate_username=_str("SMSGATE_USERNAME"),
            smsgate_password=os.environ.get("SMSGATE_PASSWORD", ""),
            sms_template=_str("SMS_TEMPLATE", cls.sms_template) or cls.sms_template,
            sms_welcome_template=_str("SMS_WELCOME_TEMPLATE", cls.sms_welcome_template) or cls.sms_welcome_template,
            sms_recovery_template=_str("SMS_RECOVERY_TEMPLATE", cls.sms_recovery_template) or cls.sms_recovery_template,
            sms_on_recovery=_bool("SMS_ON_RECOVERY", True),
            sms_style=_str("SMS_STYLE", "tailored").lower() or "tailored",
            sms_lang=_str("SMS_LANG", "per_user").lower() or "per_user",
            sms_team_lang=_str("SMS_TEAM_LANG", "both").lower() or "both",
            sms_preview=_str("SMS_PREVIEW", "auto").lower() or "auto",
            circuit_rated_a=_float("CIRCUIT_RATED_A", 16),
            tariff_per_kwh=_float("TARIFF_PER_KWH", 0),
            tariff_currency=_str("TARIFF_CURRENCY", "AMD") or "AMD",
            sms_always_notify=[p.strip() for p in _str("SMS_ALWAYS_NOTIFY").split(",") if p.strip()],
            sms_cooldown_s=_float("SMS_COOLDOWN_SECONDS", 60),
            sms_max_per_number=_int("SMS_MAX_PER_NUMBER", 5),
            sms_max_per_hour=_int("SMS_MAX_PER_HOUR", 200),
            subscriber_ttl_hours=_float("SUBSCRIBER_TTL_HOURS", 24),
            public_base_url=_str("PUBLIC_BASE_URL").rstrip("/"),
            admin_token=os.environ.get("ADMIN_TOKEN", ""),
            live_public=_bool("LIVE_PUBLIC", True),
        )
