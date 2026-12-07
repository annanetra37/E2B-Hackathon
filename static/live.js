// Live tab: one real mini-substation, updated over Server-Sent Events.
const KIOSK = new URLSearchParams(location.search).get("kiosk") === "1";
const WINDOW_S = 120;
const ST_CLASS = { green: "ok", amber: "warning", red: "fault", grey: "offline" };
const ST_TEXT = { green: "Normal", amber: "High load", red: "UNUSUAL · POWER SPIKE", grey: "No data" };
const IDLE_W = 1;   // below this nothing is switched on

// What is plugged in, in plain words (the LED is the normal case, a heavy appliance is not)
function loadText(p) {
  if (typeof p !== "number") return "";
  if (S.status === "red") return t("Unusual: something extra is drawing power");
  if (S.status === "amber") return t("High load");
  if (p < IDLE_W) return t("Nothing switched on");
  return t("Normal use");
}

const $ = id => document.getElementById(id);
const nf0 = new Intl.NumberFormat(undefined, { maximumFractionDigits: 0 });
const nf1 = new Intl.NumberFormat(undefined, { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const nf2 = new Intl.NumberFormat(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const fmt = (v, f) => (typeof v === "number" && isFinite(v) ? f.format(v) : "–");
const timeOf = iso => clock(iso);      // station time zone (Armenia), see common.js

// on/off (DI) mode texts
const DI_TEXT = {
  green: "Supplying electricity",
  red: "There is a problem: the substation is not providing electricity",
  grey: "No data from gateway",
};
// DI_ALARM=overload: lamp ON (input 1) = overload, lamp OFF = normal
const OVL_TEXT = { green: "Normal operation", red: "There is a problem: the substation is overloaded", grey: "No data from gateway" };
const isOverloadMode = () => S.diAlarm === "overload";
const DI_WINDOW_S = 600;
function fmtDur(sec) {
  sec = Math.max(0, Math.round(sec));
  if (sec < 60) return `${sec} s`;
  const m = Math.floor(sec / 60), s = sec % 60;
  if (m < 60) return s ? `${m} min ${s} s` : `${m} min`;
  return `${Math.floor(m / 60)} h ${m % 60} min`;
}

const S = {
  signal: "power", diAlarm: "outage", supplyOn: null, confirmedSince: null, bridgeOnline: null, lastDi: null, diPoints: [],
  status: "grey", source: "live", station: null, thresholds: { warnW: 600, alarmW: 1000 },
  points: [],            // {t: ms (server time), p: W}
  lastSeenLocal: null,   // Date.now() when the last fresh reading arrived
  lastPower: null, skewMs: 0, events: [],
};

$("banner-text").textContent = t("Waiting for data");
$("conn-text").textContent = t("Connecting…");
$("station-name").textContent = t("Live demo");

if (KIOSK) {
  document.body.classList.add("kiosk");
  $("qr-corner").hidden = false;
  document.addEventListener("click", () => {      // full screen needs a user gesture
    if (!document.fullscreenElement && document.documentElement.requestFullscreen) {
      document.documentElement.requestFullscreen().catch(() => {});
    }
  }, { once: true });
}

// ------------------------------------------------------------------ map
const map = L.map("map", { zoomControl: !KIOSK, attributionControl: true }).setView([40.1777, 44.5126], 12);
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 18,
  attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
}).addTo(map);
let marker = null;

// 0 W (nothing switched on) and no problem: a hollow dot, so "idle" reads differently from "on"
function isIdle() { return S.signal === "power" && S.status !== "grey" && typeof S.lastPower === "number" && S.lastPower < IDLE_W; }
function markerKey() { return `${S.status}${isIdle() ? "-idle" : ""}`; }

function markerIcon() {
  return L.divIcon({
    className: "",
    html: isIdle()
      ? `<div class="live-marker st-${ST_CLASS[S.status]} idle"><span class="ring"></span><span class="ring r2"></span><span class="core"></span></div>`
      : `<div class="live-pin big st-${ST_CLASS[S.status]}"><span class="halo"></span><span class="halo h2"></span><span class="pin-core"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M13.5 2 5 13.5h5.5L9.5 22 19 9.5h-5.5z" fill="currentColor"/></svg></span></div>`,
    iconSize: isIdle() ? [34, 34] : [60, 60], iconAnchor: isIdle() ? [17, 17] : [30, 30],
  });
}

function tooltipHtml() {
  const name = S.station ? esc(S.station.name) : t("Live demo");
  if (S.signal === "di") {
    const w = S.status === "grey" ? t("no data") : isOverloadMode() ? (S.status === "red" ? t("OVERLOAD") : t("Normal"))
      : S.status === "red" ? t("Electricity OFF") : t("Electricity ON");
    return `<b>${name}</b><br>${esc(w)}`;
  }
  const p = S.status === "grey" ? t("no data") : `${fmt(S.lastPower, nf0)} W`;
  return `<b>${name}</b><br>${p}`;
}

function renderMarker() {
  if (!S.station) return;
  if (!marker) {
    marker = L.marker([S.station.lat, S.station.lng], { icon: markerIcon(), title: S.station.name, keyboard: true })
      .addTo(map).on("click", toggleScheme);
    const phone = window.matchMedia("(max-width: 860px)").matches;
    marker.bindTooltip(tooltipHtml(), { permanent: true, direction: phone ? "top" : "right", offset: phone ? [0, -30] : [26, 0],
                                        className: "ss-label live-tt" });
    marker._st = markerKey();
    map.setView([S.station.lat, S.station.lng], 12);
  } else if (marker._st !== markerKey()) {
    marker.setIcon(markerIcon());
    marker._st = markerKey();
  }
  marker.setTooltipContent(tooltipHtml());
}

// ------------------------------------------------------------------ mini scheme (marker click)
function toggleScheme() { $("mini-scheme").hidden = !$("mini-scheme").hidden; renderScheme(); }
$("ms-close").addEventListener("click", () => { $("mini-scheme").hidden = true; });
function renderScheme() {
  const cls = ST_CLASS[S.status];
  $("ms-tag").setAttribute("class", `st-${cls}`);
  if (S.signal === "di") {
    const ovl = isOverloadMode();
    $("ms-status").textContent = t(S.status === "grey" ? "UNKNOWN" : ovl ? (S.status === "red" ? "OVERLOAD" : "NORMAL")
      : S.status === "green" ? "ON" : "OFF");
    $("ms-power").textContent = t(S.status === "grey" ? "no data" : ovl ? (S.status === "red" ? "Overload" : "Normal")
      : S.status === "green" ? "Supplying electricity" : "Supply lost");
    $("ms-feeder").setAttribute("class", S.status === "green" ? "cond kv04" : "cond dead");
  } else {
    $("ms-status").textContent = t(ST_TEXT[S.status]);
    $("ms-power").textContent = S.status === "grey" ? t("no data") : `${fmt(S.lastPower, nf0)} W`;
    $("ms-feeder").setAttribute("class", S.status === "grey" ? "cond dead" : "cond kv04");
  }
  if (S.station) $("ms-title").textContent = S.station.name;
}

// ------------------------------------------------------------------ status, tiles
function renderStatus() {
  const cls = ST_CLASS[S.status] || "offline";
  const b = $("banner");
  b.className = `status-banner st-${cls}`;
  if (S.signal === "di") {
    const en = isOverloadMode() ? OVL_TEXT : DI_TEXT;
    $("banner-text").textContent = t(en[S.status] || "");
    renderDi();
  } else {
    let text = t(ST_TEXT[S.status]);
    if (S.status === "red" && typeof S.lastPower === "number") text += ` · ${fmt(S.lastPower, nf0)} W`;
    $("banner-text").textContent = text;
  }
  document.body.dataset.status = S.status;
  $("sim-label").hidden = S.source !== "simulator";
  renderMarker();
  renderScheme();
  if (typeof S.lastPower === "number") $("t-load").textContent = loadText(S.lastPower);
}

// ------------------------------------------------------------------ on/off (DI) layout
function applyLayout() {
  const di = S.signal === "di";
  $("di-box").hidden = !di; $("di-chart-box").hidden = !di;
  $("power-tiles").hidden = di; $("power-chart-box").hidden = di;
  document.body.classList.toggle("di-mode", di);
}

function renderDi() {
  const ovl = isOverloadMode();
  // S.supplyOn = "all is well" (true) / "alarm" (false) as confirmed by the server, in both modes
  const good = S.status === "grey" ? null : S.supplyOn;
  const v = t(good == null ? "UNKNOWN" : ovl ? (good ? "NORMAL" : "OVERLOAD") : (good ? "ON" : "OFF"));
  const cls = good == null ? "unknown" : good ? "on" : "off";
  const el = $("di-val");
  el.textContent = v;
  el.className = `tile-val di-val di-${cls}`;
  $("di-label").textContent = t(ovl ? "Load" : "Electricity");
  let since = "";
  if (S.confirmedSince && S.status !== "grey") {
    const t0 = new Date(S.confirmedSince).getTime();
    since = t("since {time} ({dur})", { time: timeOf(S.confirmedSince), dur: fmtDur((Date.now() + S.skewMs - t0) / 1000) });
  } else if (S.status === "grey") {
    const last = S.supplyOn == null ? null : t(ovl ? (S.supplyOn ? "NORMAL" : "OVERLOAD") : (S.supplyOn ? "ON" : "OFF"));
    since = last == null ? t("state unknown") : t("state unknown · last known: {v}", { v: last });
  }
  $("di-since").textContent = since;
  $("di-input").textContent = S.lastDi == null ? "" :
    t("Gateway input: di1 = {v}", { v: S.lastDi ? 1 : 0 }) + (ovl ? ` (${t(S.lastDi ? "light on" : "light off")})` : "");
  $("di-chart-title").textContent = t(ovl ? "Load, last 10 minutes" : "Electricity, last 10 minutes");
  $("lg-good").textContent = t(ovl ? "Normal" : "On"); $("lg-bad").textContent = t(ovl ? "Overload" : "Off");
  $("di-bridge").textContent = S.source === "simulator" ? t("Simulator is on air")
    : S.bridgeOnline === true ? t("DI bridge online") : S.bridgeOnline === false ? t("DI bridge OFFLINE") : "";
  $("di-bridge").className = `di-bridge ${S.bridgeOnline === false && S.source !== "simulator" ? "bad" : ""}`;
}

function applyStatus(s) {
  S.status = s.status; S.source = s.source;
  if (s.signal) S.signal = s.signal;
  if (s.diAlarm) S.diAlarm = s.diAlarm;
  if ("supplyOn" in s) S.supplyOn = s.supplyOn;
  if ("confirmedSince" in s) S.confirmedSince = s.confirmedSince;
  if ("bridgeOnline" in s) S.bridgeOnline = s.bridgeOnline;
  applyLayout();
}

function renderReading(r) {
  if (S.signal === "di") {
    if (typeof r.supplyOn === "boolean") S.lastDi = r.supplyOn;
    renderDi();
    if (marker) renderMarker();
    return;
  }
  S.lastPower = r.powerW;
  $("t-power").textContent = typeof r.powerW === "number" && r.powerW < 100 ? fmt(r.powerW, nf1) : fmt(r.powerW, nf0);
  $("t-load").textContent = loadText(r.powerW);
  if (S.status === "red") $("banner-text").textContent = `${t(ST_TEXT.red)} · ${fmt(r.powerW, nf0)} W`;
  $("t-current").textContent = fmt(r.currentA, nf2);
  $("t-voltage").textContent = fmt(r.voltageV, nf1);
  $("t-pf").textContent = fmt(r.pf, nf2);
  $("t-freq").textContent = fmt(r.freqHz, nf2);
  if (marker) renderMarker();
  if (!$("mini-scheme").hidden) renderScheme();
}

function renderUpdated() {
  const el = $("updated");
  if (S.lastSeenLocal == null) { el.textContent = t("No data yet"); return; }
  const s = Math.max(0, Math.round((Date.now() - S.lastSeenLocal) / 1000));
  el.textContent = s <= 1 ? t("Updated just now") : t("Updated {s} s ago", { s: nf0.format(s) });
  el.classList.toggle("stale", S.status === "grey");
}

// ------------------------------------------------------------------ events
function eventText(e) {
  const base = eventText0(e);
  if (e.kind !== "incident") return base;
  const extra = [];
  if (typeof e.alertS === "number") extra.push(t("alert in {s} s", { s: e.alertS.toFixed(1) }));
  if (e.ackBy) extra.push(t("ack {name} ({s} s)", { name: e.ackBy, s: (e.ackS ?? 0).toFixed(0) }));
  return extra.length ? `${base} · ${extra.join(" · ")}` : base;
}

function eventText0(e) {
  const sms = e.smsSent ? ` · ${t((S.alertChannel || window.ALERT_CHANNEL) === "email" ? "email to {n}" : "SMS to {n}", { n: e.smsSent })}` : "";
  if (S.signal === "di") {
    if (e.toState === "red" && e.fromState !== "red") {
      const lasted = e.durationS != null ? ` · ${t("lasted {d}", { d: fmtDur(e.durationS) })}` : (e.id === S.events.find(x => x.toState === "red")?.id && S.status === "red" ? ` · ${t("ongoing")}` : "");
      return `${e.message || t(isOverloadMode() ? "Overload" : "Supply lost")}${lasted}${sms}`;
    }
    return `${e.message || e.toState}${sms}`;
  }
  if (e.toState === "red") {
    let txt = t("Power spike");
    const usual = /usual ([\d,.]+) W/.exec(e.message || "");
    if (usual) txt += ` (usual ${usual[1]} W)`;
    if (e.peakW) txt += ` · peak ${nf0.format(e.peakW)} W`;
    return txt + sms;
  }
  return (e.message || `${e.fromState} → ${e.toState}`) + sms;
}

function renderEvents() {
  const list = $("events");
  if (!S.events.length) { list.innerHTML = `<li><span></span><span class="hint">${esc(t("No events yet."))}</span></li>`; return; }
  list.innerHTML = S.events.slice(0, 10).map(e => `
    <li class="st-${ST_CLASS[e.toState] || "offline"}"><span class="ev-time">${timeOf(e.ts)}</span>
    <span class="ev-text"><span class="mark"></span>${esc(eventText(e))}</span></li>`).join("");
}

// ------------------------------------------------------------------ incident: time-to-alert + acknowledge
const secs = v => (typeof v === "number" ? `${v.toFixed(1)} s` : "–");
function channelWord() { return (S.alertChannel || window.ALERT_CHANNEL) === "email" ? "email" : "SMS"; }

// The box shows the incident going on now (with "I'm on it"); after it ends it stays for 10 minutes
// as a short "last incident" summary, without the button: there is nothing left to take on.
const LAST_INCIDENT_SHOWN_MS = 10 * 60e3;
function renderIncident() {
  const box = $("incident-box"), e = S.incident;
  const now = Date.now() + S.skewMs;
  const ongoing = !!e && !e.endedAt;
  const fresh = e && (ongoing || now - new Date(e.endedAt).getTime() < LAST_INCIDENT_SHOWN_MS);
  box.hidden = !fresh;
  if (!fresh) return;
  $("inc-head").textContent = ongoing ? t("Overload in progress")
    : t("Last incident · ended {time} · lasted {d}", { time: clock(e.endedAt, false), d: fmtDur(e.durationS ?? 0) });
  $("tta-screen").textContent = secs(e.screenS);
  $("tta-alert-label").textContent = t(`Switch → ${channelWord()}`);
  $("tta-alert").textContent = typeof e.alertS === "number" ? secs(e.alertS)
    : e.notifiedAt ? "–" : t(e.endedAt ? "not sent" : "sending…");
  if (e.ackBy) {
    $("ack-text").textContent = t("Acknowledged by {name} at {time}, {s} s after alert", { name: e.ackBy, time: clock(e.ackAt, false), s: Math.round(e.ackS ?? 0) });
    $("ack-text").className = "ack-text done";
  } else {
    $("ack-text").textContent = t(ongoing ? "Not acknowledged yet" : "Ended without acknowledgement");
    $("ack-text").className = "ack-text";
  }
  $("ack-form").hidden = !!e.ackBy || !ongoing;
  box.classList.toggle("ongoing", ongoing);
}
setInterval(renderIncident, 15000);      // drop the summary once its 10 minutes are over

$("ack-name").value = (() => { try { return localStorage.getItem("gbOperator") || ""; } catch (e) { return ""; } })();
$("ack-form").addEventListener("submit", async ev => {
  ev.preventDefault();
  const name = $("ack-name").value.trim() || "Operator";
  try { localStorage.setItem("gbOperator", name); } catch (e) {}
  try {
    const r = await fetch("/api/live/ack", { method: "POST", headers: { "Content-Type": "application/json" },
                                             body: JSON.stringify({ name }) });
    const body = await r.json().catch(() => ({}));
    if (r.ok) { S.incident = body; renderIncident(); upsertEvent(body); }
    else {
      $("ack-text").textContent = t(body.detail === "already_acknowledged" ? "Already acknowledged"
        : body.detail === "incident_ended" ? "Already back to normal" : "No open incident");
      try { S.incident = (await getJSON("/api/live/incident")).incident; renderIncident(); } catch (e2) {}
    }
  } catch (e) { $("ack-text").textContent = t("No connection, try again"); }
});

// redraw every text built here when EN / ՀՅ is switched
window.addEventListener("langchange", () => {
  renderStatus(); renderEvents(); renderIncident(); renderUpdated(); dirty = true;
  if ($("conn").classList.contains("on")) setConn(true, t("Live"));
});

// ------------------------------------------------------------------ KPI strip (last 24 h)
let kpiTimer = null;
async function loadKpis() {
  try {
    const a = await getJSON("/api/live/analytics?hours=24");
    const k = a.kpis;
    $("k-inc").textContent = k.incidents;
    $("k-min").textContent = k.overloadMinutes.toFixed(1);
    $("k-alert").textContent = k.avgAlertS == null ? "–" : `${k.avgAlertS.toFixed(1)} s`;
    $("k-up").textContent = k.uptimePct == null ? "–" : `${k.uptimePct.toFixed(1)} %`;
  } catch (e) { /* keep the last numbers */ }
}
function scheduleKpis(delay = 1500) { clearTimeout(kpiTimer); kpiTimer = setTimeout(loadKpis, delay); }
setInterval(loadKpis, 30000);

function upsertEvent(e) {
  if (e.kind === "incident" && (!S.incident || e.id >= S.incident.id)) { S.incident = e; renderIncident(); }
  scheduleKpis();
  const i = S.events.findIndex(x => x.id === e.id);
  if (i >= 0) S.events[i] = e; else S.events.unshift(e);
  S.events.sort((a, b) => (b.ts > a.ts ? 1 : b.ts < a.ts ? -1 : b.id - a.id));
  S.events = S.events.slice(0, 10);
  renderEvents();
}

// ------------------------------------------------------------------ chart (canvas, append-only data)
const canvas = $("chart");
const ctx = canvas.getContext("2d");
let dirty = true;

function css(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }

function drawChart() {
  const dpr = window.devicePixelRatio || 1;
  const w = canvas.clientWidth, h = canvas.clientHeight;
  if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
    canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr);
  }
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  const padL = 46, padR = 8, padT = 8, padB = 20;
  const now = Date.now() + S.skewMs;
  const t0 = now - WINDOW_S * 1000;
  const pts = S.points.filter(p => p.t >= t0 - 2000);
  const maxP = Math.max(S.thresholds.alarmW * 1.3, ...pts.map(p => p.p * 1.1), 100);
  const x = t => padL + (t - t0) / (WINDOW_S * 1000) * (w - padL - padR);
  const y = p => padT + (1 - p / maxP) * (h - padT - padB);

  ctx.font = `12px ${css("font-family") || "sans-serif"}`;
  ctx.fillStyle = css("--muted"); ctx.strokeStyle = css("--rule"); ctx.lineWidth = 1;
  const step = maxP > 3000 ? 1000 : 500;
  for (let v = 0; v <= maxP; v += step) {
    ctx.beginPath(); ctx.moveTo(padL, y(v)); ctx.lineTo(w - padR, y(v)); ctx.stroke();
    ctx.fillText(nf0.format(v), 4, y(v) + 4);
  }
  ctx.fillText("−2 min", padL, h - 4);
  ctx.textAlign = "right"; ctx.fillText("now", w - padR, h - 4); ctx.textAlign = "left";

  for (const [val, color] of [[S.thresholds.warnW, css("--warn")], [S.thresholds.alarmW, css("--fault")]]) {
    ctx.save(); ctx.setLineDash([6, 4]); ctx.strokeStyle = color; ctx.lineWidth = 1.5;
    ctx.beginPath(); ctx.moveTo(padL, y(val)); ctx.lineTo(w - padR, y(val)); ctx.stroke(); ctx.restore();
  }

  if (pts.length) {
    ctx.save();
    ctx.beginPath(); ctx.rect(padL, 0, w - padL - padR, h); ctx.clip();
    ctx.beginPath();
    pts.forEach((p, i) => (i ? ctx.lineTo(x(p.t), y(p.p)) : ctx.moveTo(x(p.t), y(p.p))));
    ctx.strokeStyle = css("--ink"); ctx.lineWidth = 2; ctx.lineJoin = "round"; ctx.stroke();
    ctx.lineTo(x(pts[pts.length - 1].t), y(0)); ctx.lineTo(x(pts[0].t), y(0)); ctx.closePath();
    ctx.fillStyle = S.status === "red" ? "rgba(207,51,40,0.14)" : "rgba(29,43,51,0.07)"; ctx.fill();
    ctx.restore();
  }
  $("lg-warn-v").textContent = `${nf0.format(S.thresholds.warnW)} W`;
  $("lg-alarm-v").textContent = `${nf0.format(S.thresholds.alarmW)} W`;
}

// on/off step chart: green = on, red = off, blank = no data (gap longer than the stale time)
const diCanvas = $("di-chart");
const dctx = diCanvas.getContext("2d");
function drawDiChart() {
  const dpr = window.devicePixelRatio || 1;
  const w = diCanvas.clientWidth, h = diCanvas.clientHeight;
  if (!w) return;
  if (diCanvas.width !== Math.round(w * dpr) || diCanvas.height !== Math.round(h * dpr)) {
    diCanvas.width = Math.round(w * dpr); diCanvas.height = Math.round(h * dpr);
  }
  dctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  dctx.clearRect(0, 0, w, h);
  const padL = 34, padR = 8, padT = 10, padB = 20;
  const now = Date.now() + S.skewMs, t0 = now - DI_WINDOW_S * 1000;
  const x = t => padL + Math.max(0, t - t0) / (DI_WINDOW_S * 1000) * (w - padL - padR);
  const yOn = padT, yOff = padT + (h - padT - padB) * 0.55, base = h - padB;
  dctx.font = `12px ${css("font-family") || "sans-serif"}`;
  dctx.fillStyle = css("--muted");
  const [goodLbl, badLbl] = isOverloadMode() ? ["OK", "OVL"] : ["ON", "OFF"];
  dctx.fillText(goodLbl, 4, yOn + 12); dctx.fillText(badLbl, 4, yOff + 12);
  dctx.fillText(t("−10 min"), padL, h - 4);
  dctx.textAlign = "right"; dctx.fillText(t("now"), w - padR, h - 4); dctx.textAlign = "left";
  dctx.strokeStyle = css("--rule"); dctx.beginPath(); dctx.moveTo(padL, base); dctx.lineTo(w - padR, base); dctx.stroke();
  const gap = Math.max(3, (window.STALE_S || 10)) * 1000;
  // merge readings into runs of the same value; a silence longer than the stale time ends a run
  const pts = S.diPoints.filter(p => p.t >= t0 - gap).sort((a, b) => a.t - b.t);
  const runs = [];
  for (let i = 0; i < pts.length; i++) {
    const a = pts[i], next = pts[i + 1];
    let end = next ? Math.min(next.t, a.t + gap) : Math.min(now, a.t + gap);
    const last = runs[runs.length - 1];
    if (last && last.on === a.on && a.t - last.end < 1) last.end = end;
    else runs.push({ on: a.on, start: a.t, end });
  }
  for (const r of runs) {
    if (r.end <= t0) continue;
    const xa = Math.round(x(Math.max(r.start, t0))), xb = Math.round(x(r.end));
    const top = r.on ? yOn : yOff;
    dctx.fillStyle = r.on ? css("--ok") : css("--fault");
    dctx.fillRect(xa, top, Math.max(2, xb - xa), base - top);
  }
}
function addDiPoint(r) {
  if (typeof r.supplyOn !== "boolean") return;
  // chart rows: top/green = all is well, bottom/red = alarm (overload mode: lamp ON is the alarm)
  S.diPoints.push({ t: new Date(r.ts).getTime(), on: isOverloadMode() ? !r.supplyOn : r.supplyOn });
  const cutoff = Date.now() + S.skewMs - (DI_WINDOW_S + 30) * 1000;
  while (S.diPoints.length && S.diPoints[0].t < cutoff) S.diPoints.shift();
  dirty = true;
}

function addPoint(r) {
  if (typeof r.supplyOn === "boolean") { addDiPoint(r); return; }
  if (typeof r.powerW !== "number") return;
  S.points.push({ t: new Date(r.ts).getTime(), p: r.powerW });
  const cutoff = Date.now() + S.skewMs - (WINDOW_S + 10) * 1000;
  while (S.points.length && S.points[0].t < cutoff) S.points.shift();
  dirty = true;
}

function frame() {
  if (dirty) { if (S.signal === "di") drawDiChart(); else drawChart(); dirty = false; }
  requestAnimationFrame(frame);
}
requestAnimationFrame(frame);
setInterval(() => { dirty = true; renderUpdated(); if (S.signal === "di") renderDi(); }, 500);     // scroll the time axis, refresh "n s ago"
window.addEventListener("resize", () => { dirty = true; });

// ------------------------------------------------------------------ data loading + SSE
async function loadAll() {
  const st = await getJSON("/api/live/state");
  if (st.timeZone) window.APP_TZ = st.timeZone;
  applyStatus(st);
  window.STALE_S = st.staleAfterS;
  const [hist, ev] = await Promise.all([
    getJSON(`/api/live/history?seconds=${S.signal === "di" ? DI_WINDOW_S : WINDOW_S}`), getJSON("/api/live/events?limit=10"),
  ]);
  S.skewMs = new Date(st.serverTime).getTime() - Date.now();
  S.station = st.station; S.thresholds = st.thresholds;
  $("station-name").textContent = st.station.name;
  document.title = `Live · ${st.station.name}`;
  if (st.lastReading) {
    renderReading(st.lastReading);
    S.lastSeenLocal = new Date(st.lastReading.ts).getTime() - S.skewMs;
  }
  S.points = []; S.diPoints = [];
  hist.readings.filter(r => !r.late).forEach(addPoint);
  S.events = ev.events;
  S.alertChannel = st.alertChannel;
  try { S.incident = (await getJSON("/api/live/incident")).incident; } catch (e) { S.incident = null; }
  renderEvents(); renderStatus(); renderUpdated(); renderIncident(); loadKpis();
}

let es = null, retry = 0, retryTimer = null;

function setConn(ok, text) {
  $("conn").className = `conn ${ok ? "on" : "off"}`;
  $("conn-text").textContent = text;
}

function connect() {
  clearTimeout(retryTimer);
  if (es) es.close();
  es = new EventSource("/api/live/stream");
  es.addEventListener("open", async () => {
    setConn(true, t("Live"));
    if (retry > 0) { try { await loadAll(); } catch (e) { /* next message will fix it */ } }
    retry = 0;
  });
  es.addEventListener("reading", m => {
    const r = JSON.parse(m.data);
    if (r.late) return;                         // cache back-fill: stored, but not "live"
    S.lastSeenLocal = Date.now();
    renderReading(r); addPoint(r); renderUpdated();
  });
  es.addEventListener("status", m => {
    applyStatus(JSON.parse(m.data));
    renderStatus(); renderEvents(); dirty = true;
  });
  es.addEventListener("event", m => upsertEvent(JSON.parse(m.data)));
  es.addEventListener("sms", m => window.showSmsPreview && showSmsPreview(JSON.parse(m.data)));
  es.addEventListener("thresholds", m => { S.thresholds = JSON.parse(m.data); dirty = true; renderStatus(); });
  es.addEventListener("error", () => {
    es.close();
    const delay = Math.min(30000, 1000 * 2 ** retry++);
    setConn(false, t("Reconnecting in {s} s…", { s: Math.round(delay / 1000) }));
    retryTimer = setTimeout(connect, delay);
  });
}

(async function start() {
  try { await loadAll(); } catch (e) { retry = 1; setConn(false, t("Can't reach the server. Retrying…")); }
  connect();
})();
