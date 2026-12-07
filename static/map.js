// Map page: Armenia, every substation as a marker; the live (real) station stands out as a big pin.
// Left: summary, the live station card, a filterable list and the latest changes.
const map = L.map("map", { zoomSnap: 0.25 }).setView([40.1, 45.0], 8);
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 18,
  attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
}).addTo(map);
// the live station draws above every other marker and label
map.createPane("livePane").style.zIndex = 680;

// legend
const legend = L.control({ position: "bottomleft" });
legend.onAdd = () => {
  const d = L.DomUtil.create("div", "map-legend");
  d.id = "legend";
  return d;
};
legend.addTo(map);
function renderLegend() {
  document.getElementById("legend").innerHTML = `
    <div class="lg-live"><span class="lg-pin"></span>${esc(t("Live station"))}</div>
    <div><span class="lg-shape primary"></span>${esc(t("Primary substation, 110/10 kV"))}</div>
    <div><span class="lg-shape distribution"></span>${esc(t("Transformer station, to 0.4 kV"))}</div>
    <div class="lg-colors"><span class="st-ok"><i></i>${esc(t("Working"))}</span><span class="st-warning"><i></i>${esc(t("Warning"))}</span><span class="st-fault"><i></i>${esc(t("Problem"))}</span><span class="st-offline"><i></i>${esc(t("No data"))}</span></div>`;
}
renderLegend();

const markers = {};
const narrow = window.matchMedia("(max-width: 860px)").matches;   // phones: no permanent labels
let fitted = false, filter = "all", lastSubs = [], lastLive = null, lastEvents = [];

function icon(s) {
  return L.divIcon({
    className: "",
    html: `<div class="ss-marker ${s.type} st-${s.status}"><span class="ring"></span><span class="core"></span></div>`,
    iconSize: [26, 26], iconAnchor: [13, 13],
  });
}

function openStation(id) { window.location.href = `/substation/${encodeURIComponent(id)}`; }

// ------------------------------------------------------------------ the live (real) station among the grid
const LIVE_STATUS = { green: "ok", amber: "warning", red: "fault", grey: "offline" };
let liveMarker = null, liveKey = "";
async function loadLive() {
  try {
    const st = await getJSON("/api/live/state");
    const status = LIVE_STATUS[st.status] || "offline";
    const ovl = st.signal === "di" && st.diAlarm === "overload";
    const word = { ok: "Normal", offline: "No data", warning: "High load",
                   fault: ovl ? "OVERLOAD" : st.signal === "di" ? "Supply lost" : "Power spike" }[status];
    return { id: "__live__", live: true, name: st.station.name, region: "Live", lat: st.station.lat, lon: st.station.lng,
             status, type: "live", word };
  } catch (e) { return null; }
}
const BOLT = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M13.5 2 5 13.5h5.5L9.5 22 19 9.5h-5.5z" fill="currentColor"/></svg>`;
function liveIcon(s) {
  return L.divIcon({
    className: "",
    html: `<div class="live-pin st-${s.status}"><span class="halo"></span><span class="halo h2"></span><span class="pin-core">${BOLT}</span></div>`,
    iconSize: [48, 48], iconAnchor: [24, 24],
  });
}
function liveLabel(s) {
  return `<span class="live-badge">LIVE</span><span class="lc-name">${esc(s.name)}</span><span class="lc-word st-${s.status}"><i></i>${esc(t(s.word))}</span>`;
}
function livePopup(s) {
  return `<div class="live-pop"><b>${esc(s.name)}</b><span class="st-${s.status}"><i></i>${esc(t(s.word))}</span>
    <a class="btn" href="/live">${esc(t("Open live view"))} →</a><a class="btn secondary" href="/analytics">${esc(t("Analytics"))}</a></div>`;
}
function renderLive(s) {
  const card = document.getElementById("live-card");
  card.hidden = !s;
  if (!s) return;
  card.className = `live-card st-${s.status}`;
  document.getElementById("lc-name").textContent = s.name;
  document.getElementById("lc-state").textContent = t(s.word);
  if (!liveMarker) {
    liveMarker = L.marker([s.lat, s.lon], { icon: liveIcon(s), title: s.name, pane: "livePane", zIndexOffset: 10000, keyboard: true })
      .bindPopup(livePopup(s), { className: "live-popup", offset: [0, -14] }).addTo(map);
    liveMarker.bindTooltip(liveLabel(s), { permanent: true, direction: "top", offset: [0, -26], pane: "livePane",
                                           className: `live-chip st-${s.status}`, interactive: true });
    liveMarker.getTooltip().on?.("click", () => liveMarker.openPopup());
  }
  const key = s.status + s.word + (window.LANG || "en");
  if (key !== liveKey) {
    liveMarker.setIcon(liveIcon(s));
    liveMarker.setPopupContent(livePopup(s));
    liveMarker.setTooltipContent(liveLabel(s));
    const el = liveMarker.getTooltip().getElement();
    if (el) el.className = el.className.replace(/\bst-\w+/g, "").trim() + ` st-${s.status}`;
    liveKey = key;
  }
}
document.getElementById("lc-locate").addEventListener("click", () => {
  if (!liveMarker) return;
  map.flyTo(liveMarker.getLatLng(), 12, { duration: 0.8 });
  map.once("moveend", () => liveMarker.openPopup());
});

// ------------------------------------------------------------------ list + summary
const isBad = s => s.status === "fault" || s.status === "offline";

function renderSummary(all) {
  const bad = all.filter(isBad).length;
  const warn = all.filter(s => s.status === "warning").length;
  const good = all.length - bad - warn;
  document.getElementById("summary").innerHTML = `
    <span class="stat st-ok"><b>${good}</b>${esc(t("working"))}</span>
    ${bad ? `<span class="stat st-fault"><b>${bad}</b>${esc(t("problem"))}</span>` : ""}
    ${warn ? `<span class="stat st-warning"><b>${warn}</b>${esc(t("warning"))}</span>` : ""}
    <span class="stat total"><b>${all.length}</b>${esc(t("total"))}</span>`;
  document.getElementById("f-all").textContent = all.length;
  document.getElementById("f-bad").textContent = bad + warn;
  document.getElementById("f-ok").textContent = good;
}

function renderList() {
  const all = lastLive ? [lastLive, ...lastSubs] : lastSubs;
  renderSummary(all);
  const shown = lastSubs.filter(s => filter === "all" || (filter === "bad" ? s.status !== "ok" : s.status === "ok"));
  const sorted = shown.sort((a, b) => (SEVERITY[b.status] - SEVERITY[a.status]) || a.name.localeCompare(b.name));
  document.getElementById("list").innerHTML = sorted.length ? sorted.map(s => `
    <li class="st-${esc(s.status)}">
      <a href="/substation/${encodeURIComponent(s.id)}" data-id="${esc(s.id)}">
        <span class="dot shape-${esc(s.type)}" aria-hidden="true"></span>
        <span class="sub-main">
          <span class="sub-name">${esc(s.name)}</span>
          <span class="sub-headline">${esc(s.headline)}</span>
        </span>
        <span class="sub-side"><span class="pill">${esc(STATUS_WORD[s.status] || s.status)}</span><span class="sub-region">${esc(s.region)}</span></span>
      </a>
    </li>`).join("") : `<li class="empty hint">${esc(t("No substations in this filter."))}</li>`;
}
document.querySelector(".filter-tabs").addEventListener("click", ev => {
  const b = ev.target.closest("[data-filter]");
  if (!b) return;
  filter = b.dataset.filter;
  document.querySelectorAll("[data-filter]").forEach(x => x.setAttribute("aria-pressed", String(x === b)));
  renderList();
});
// hovering a row highlights its marker
document.getElementById("list").addEventListener("mouseover", ev => {
  const a = ev.target.closest("a[data-id]");
  document.querySelectorAll(".ss-marker.hl").forEach(x => x.classList.remove("hl"));
  const m = a && markers[a.dataset.id];
  if (m && m.getElement()) m.getElement().querySelector(".ss-marker")?.classList.add("hl");
});

// ------------------------------------------------------------------ markers: name-only labels for problems, details on hover
function renderMarkers(subs) {
  for (const s of subs) {
    let m = markers[s.id];
    if (!m) {
      m = markers[s.id] = L.marker([s.lat, s.lon], { icon: icon(s), keyboard: true, title: s.name, riseOnHover: true })
        .on("click", () => openStation(s.id)).addTo(map);
      m.on("mouseover", () => { m._hover = true; m.setTooltipContent(m._full); });
      m.on("mouseout", () => { m._hover = false; m.setTooltipContent(m._short); });
      m._status = null;
    }
    if (m._status !== s.status) { m.setIcon(icon(s)); m._status = s.status; }
    const permanent = s.status !== "ok" && !narrow;
    m._short = `<b>${esc(s.name)}</b>`;
    m._full = `<b>${esc(s.name)}</b><br><span class="tt-msg">${esc(s.headline)}</span><br><span class="tt-hint">${esc(t("Click a substation for its details"))}</span>`;
    const cls = `ss-label st-${s.status}`;
    if (!m.getTooltip() || m._permanent !== permanent) {
      m.unbindTooltip();
      m.bindTooltip(permanent && !m._hover ? m._short : m._full, { permanent, direction: "right", offset: [12, 0], className: cls });
      m._permanent = permanent;
    } else {
      m.setTooltipContent(m._hover || !permanent ? m._full : m._short);
      const el = m.getTooltip().getElement();
      if (el) el.className = el.className.replace(/\bst-\w+/g, "").trim() + ` st-${s.status}`;
    }
  }
  if (!fitted && subs.length) {
    const pts = subs.map(s => [s.lat, s.lon]);
    if (lastLive) pts.push([lastLive.lat, lastLive.lon]);
    map.fitBounds(L.latLngBounds(pts), narrow ? { padding: [24, 24] } : { paddingTopLeft: [40, 60], paddingBottomRight: [180, 40] });
    fitted = true;
  }
}

function renderFeed() {
  document.getElementById("feed").innerHTML = lastEvents.length
    ? lastEvents.map(e => eventItem(e, true)).join("")
    : `<li><span></span><span class="hint">${esc(t("No changes yet."))}</span></li>`;
}

async function refresh() {
  try {
    const [data, events] = await Promise.all([getJSON("/api/substations"), getJSON("/api/events?limit=12")]);
    lastLive = data.live ? await loadLive() : null;
    lastSubs = data.substations; lastEvents = events;
    renderList();
    renderLive(lastLive);
    renderMarkers(data.substations);
    renderFeed();
  } catch (err) {
    document.getElementById("summary").textContent = t("Can't reach the portal server. Retrying…");
  }
}
refresh();
setInterval(refresh, 3000);

window.addEventListener("langchange", () => {
  renderLegend(); renderList(); renderFeed(); liveKey = "";
  if (lastLive) renderLive(lastLive);
  renderMarkers(lastSubs);
});
