// Analytics page: KPIs, state timeline and incidents for the live station over a chosen window.
// The window lives in the address (?hours=24 or ?from=...&to=...) so a view can be shared or printed.
const $ = id => document.getElementById(id);
const params = new URLSearchParams(location.search);
let current = params.has("from") ? { from: params.get("from"), to: params.get("to") || "" }
                                 : { hours: Number(params.get("hours") || 24) };

const fmtS = v => (typeof v === "number" ? `${v.toFixed(1)} s` : "–");
const fmtPct = v => (typeof v === "number" ? `${v.toFixed(1)} %` : "–");
function fmtDur(sec) {
  if (typeof sec !== "number") return "–";
  sec = Math.max(0, Math.round(sec));
  if (sec < 60) return `${sec} s`;
  const m = Math.floor(sec / 60), s = sec % 60;
  if (m < 60) return s ? `${m} min ${s} s` : `${m} min`;
  const h = Math.floor(m / 60);
  return h < 48 ? `${h} h ${m % 60} min` : `${Math.floor(h / 24)} d ${h % 24} h`;
}
// date + time in the station's time zone
function stamp(iso, withDate = true) {
  if (!iso) return "–";
  const d = new Date(iso);
  const opts = { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false, timeZone: window.APP_TZ };
  if (withDate) Object.assign(opts, { day: "2-digit", month: "short" });
  try { return d.toLocaleString("en-GB", opts); } catch (e) { return d.toLocaleString(); }
}
// "2026-12-07T09:00" in the station's time zone, for the datetime-local inputs
function localInput(date) {
  const parts = Object.fromEntries(new Intl.DateTimeFormat("en-CA", {
    timeZone: window.APP_TZ, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false,
  }).formatToParts(date).map(p => [p.type, p.value]));
  return `${parts.year}-${parts.month}-${parts.day}T${parts.hour === "24" ? "00" : parts.hour}:${parts.minute}`;
}

function query() {
  return current.from ? `from=${encodeURIComponent(current.from)}&to=${encodeURIComponent(current.to || "")}`
                      : `hours=${current.hours}`;
}

async function load() {
  history.replaceState(null, "", `/analytics?${query()}`);
  $("csv-link").href = `/api/live/report.csv?${query()}`;
  document.querySelectorAll("[data-hours]").forEach(b =>
    b.setAttribute("aria-pressed", String(!current.from && Number(b.dataset.hours) === current.hours)));
  let a;
  try { a = await getJSON(`/api/live/analytics?${query()}`); }
  catch (e) { $("an-range").textContent = t("Could not load analytics. Is the live demo enabled?"); return; }
  if (a.timeZone) window.APP_TZ = a.timeZone;
  last = a;
  render(a);
}

// why an incident alerted nobody (from the send log)
const NOT_SENT = {
  cooldown: "Not sent: the same people were alerted less than {c} s earlier (cooldown)",
  daily_cap: "Not sent: daily limit per address reached",
  hourly_cap: "Not sent: hourly limit reached",
  failed: "Not sent: sending failed",
  disabled: "Not sent: alerts are switched off",
  no_recipients: "Not sent: nobody was signed up",
};
let last = null;
window.addEventListener("langchange", () => { if (last) render(last); });

function render(a) {
  const k = a.kpis;
  const word = (window.ALERT_CHANNEL || "sms") === "email" ? "email" : "SMS";
  $("an-station").textContent = a.station.name;
  document.title = `${t("Analytics")} · ${a.station.name}`;
  $("an-range").textContent = `${stamp(a.from)} → ${stamp(a.to)} (${window.APP_TZ})`;
  $("tz-note").textContent = t("Times in {tz}", { tz: window.APP_TZ });
  if (!$("from").value) { $("from").value = localInput(new Date(a.from)); $("to").value = localInput(new Date(a.to)); }

  $("k-inc").textContent = k.incidents;
  $("k-ack").textContent = !a.incidents.length ? t("none in this window")
    : t("{a} of {n} acknowledged", { a: k.acknowledged, n: a.incidents.length })
      + (k.startedBefore ? ` · ${t("{n} started earlier", { n: k.startedBefore })}` : "");
  $("k-min").textContent = k.overloadMinutes.toFixed(1);
  $("k-up").textContent = fmtPct(k.uptimePct);
  $("k-data").textContent = fmtPct(k.dataAvailabilityPct);
  $("k-screen").textContent = fmtS(k.avgScreenS);
  $("k-alert-label").textContent = t(`Switch → ${word} sent`);
  $("th-alert").textContent = t(`Switch → ${word}`);
  document.querySelectorAll(".help-alert").forEach(el => { el.textContent = t(`Switch → ${word}`); });
  $("k-alert").textContent = fmtS(k.avgAlertS);
  $("k-ackt").textContent = fmtS(k.avgAckS);

  // timeline: one coloured block per state, width = share of the window
  const t0 = new Date(a.from).getTime(), t1 = new Date(a.to).getTime(), span = Math.max(1, t1 - t0);
  const cls = { green: "ok", amber: "warn", red: "bad", grey: "grey", none: "none" };
  $("timeline").innerHTML = a.segments.map(s => {
    const w = (new Date(s.to) - new Date(s.from)) / span * 100;
    const label = t({ green: "Normal", amber: "High load", red: "Overload", grey: "No data", none: "Before monitoring" }[s.state] || s.state);
    return `<span class="tl-seg tl-${cls[s.state] || "grey"}" style="width:${w.toFixed(3)}%"
      title="${label}: ${stamp(s.from)} → ${stamp(s.to)} (${fmtDur((new Date(s.to) - new Date(s.from)) / 1000)})"></span>`;
  }).join("");
  $("tl-axis").innerHTML = [0, 0.25, 0.5, 0.75, 1].map(f =>
    `<span style="left:${f * 100}%">${stamp(new Date(t0 + f * span).toISOString(), span > 36 * 3600e3)}</span>`).join("");

  $("inc-count").textContent = a.incidents.length ? `· ${a.incidents.length}` : "";
  $("inc-body").innerHTML = a.incidents.length ? a.incidents.slice().reverse().map(i => `
    <tr class="${i.ongoing ? "ongoing" : ""}">
      <td>${i.id}</td>
      <td>${stamp(i.start)}${new Date(i.start) < new Date(a.from) ? `<br><small>${esc(t("started before this range"))}</small>` : ""}</td>
      <td>${i.ongoing ? `<span class="pill st-fault">${esc(t("ongoing"))}</span>` : stamp(i.end)}</td>
      <td>${fmtDur(i.durationS)}</td>
      <td>${fmtS(i.screenS)}</td>
      <td>${fmtS(i.alertS)}</td>
      <td>${i.notified}${i.recipients && i.recipients.length ? `<br><small>${i.recipients.map(esc).join(", ")}</small>` : ""}${
        i.notSentReason ? `<br><small class="not-sent">${esc(t(NOT_SENT[i.notSentReason] || NOT_SENT.failed, { c: a.cooldownS }))}</small>` : ""}</td>
      <td>${i.ackBy ? `${esc(i.ackBy)}<br><small>${stamp(i.ackAt, false)} · ${esc(t("{s} after alarm", { s: fmtS(i.ackS) }))}</small>` : '<span class="hint">–</span>'}</td>
    </tr>`).join("") : `<tr><td colspan="8" class="hint">${esc(t("No incidents in this window."))}</td></tr>`;
  $("an-foot").textContent = `${t("Generated {time}", { time: stamp(new Date().toISOString()) })} · ${t(a.signal === "di" ? (a.diAlarm === "overload" ? "On/off input: light on = overload" : "On/off input: off = outage") : "Energy meter")}`;
}

document.querySelectorAll("[data-hours]").forEach(b => b.addEventListener("click", () => {
  current = { hours: Number(b.dataset.hours) };
  $("from").value = ""; load();
}));
$("custom").addEventListener("submit", ev => {
  ev.preventDefault();
  current = { from: $("from").value, to: $("to").value };
  load();
});
$("print-btn").addEventListener("click", () => window.print());
fetch("/api/demo/channel", { cache: "no-store" }).then(r => r.json()).then(d => { if (d.timeZone) window.APP_TZ = d.timeZone; }).catch(() => {}).finally(load);
setInterval(() => { if (!current.from) load(); }, 30000);
