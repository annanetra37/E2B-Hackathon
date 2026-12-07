// Language switch (EN / ՀՅ) shared by every page.
// Texts are keyed by their English wording: t("Open live view") -> Armenian when ՀՅ is picked.
// HTML: <span data-i18n>English text</span> is translated in place; data-i18n-ph / -title / -aria do the
// same for placeholder, title and aria-label. The choice is remembered (localStorage "gbLang") and a
// "langchange" event lets each page redraw the texts it builds in JavaScript.
(function () {
  const HY = {
    // navigation
    "All substations": "Բոլոր ենթակայանները",
    "Map": "Քարտեզ",
    "Simulator": "Սիմուլյատոր",
    "Live": "Ուղիղ",
    "Analytics": "Վերլուծություն",
    "Admin": "Ադմին",
    "Get SMS alerts": "Ստանալ SMS ահազանգ",
    "Get email alerts": "Ստանալ ահազանգ էլ. փոստով",
    "Scan to get the SMS alert": "Սկանավորեք՝ SMS ահազանգ ստանալու համար",
    "Scan to get email alerts": "Սկանավորեք՝ ահազանգ էլ. փոստով ստանալու համար",
    "Get the SMS alert on your phone": "Ստացեք SMS ահազանգ Ձեր հեռախոսին",
    "Language": "Լեզու",

    // map page
    "Armenia power grid": "Հայաստանի էլեկտրացանց",
    "Substations": "Ենթակայաններ",
    "Loading the grid…": "Ցանցը բեռնվում է…",
    "working": "աշխատում են",
    "problem": "խնդիր",
    "warning": "զգուշացում",
    "no data": "տվյալ չկա",
    "total": "ընդամենը",
    "Live demo station": "Ուղիղ ցուցադրական ենթակայան",
    "Real data from the gateway, right now": "Իրական տվյալներ գեյթվեյից՝ հենց հիմա",
    "Open live view": "Բացել ուղիղ դիտումը",
    "Show on map": "Քարտեզում",
    "All": "Բոլորը",
    "Problems": "Խնդիրներ",
    "Working": "Աշխատող",
    "No substations in this filter.": "Այս ֆիլտրում ենթակայաններ չկան։",
    "Latest changes": "Վերջին փոփոխությունները",
    "No changes yet.": "Փոփոխություններ դեռ չկան։",
    "Primary substation, 110/10 kV": "Գլխավոր ենթակայան, 110/10 կՎ",
    "Transformer station, to 0.4 kV": "Տրանսֆորմատորային կետ, մինչև 0.4 կՎ",
    "Live station": "Ուղիղ ենթակայան",
    "Warning": "Զգուշացում",
    "Problem": "Խնդիր",
    "No data": "Տվյալ չկա",
    "Not monitored": "Չի վերահսկվում",
    "Not working": "Չի աշխատում",
    "Normal": "Նորմալ",
    "OVERLOAD": "ԳԵՐԲԵՌՆՈՒՄ",
    "Overload": "Գերբեռնում",
    "Supply lost": "Սնուցումը կորել է",
    "Power spike": "Հզորության թռիչք",
    "High load": "Բարձր բեռնվածություն",
    "Can't reach the portal server. Retrying…": "Սերվերը հասանելի չէ։ Կրկին փորձում ենք…",
    "Click a substation for its details": "Սեղմեք ենթակայանի վրա՝ մանրամասների համար",

    // live page
    "Live demo": "Ուղիղ ցուցադրություն",
    "Connecting…": "Միանում ենք…",
    "Waiting for data": "Սպասում ենք տվյալների",
    "Station analytics": "Ենթակայանի վերլուծություն",
    "Open analytics": "Բացել վերլուծությունը",
    "Last 24 hours": "Վերջին 24 ժամը",
    "incidents": "միջադեպ",
    "alarm minutes": "րոպե ահազանգ",
    "avg time to alert": "միջ. ահազանգի ժամանակ",
    "uptime": "անխափան աշխատանք",
    "Switch → screen": "Անջատիչ → էկրան",
    "Switch → email": "Անջատիչ → նամակ",
    "Switch → SMS": "Անջատիչ → SMS",
    "Your name": "Ձեր անունը",
    "I'm on it": "Զբաղվում եմ",
    "Not acknowledged yet": "Դեռ չի հաստատվել",
    "Ended without acknowledgement": "Ավարտվեց առանց հաստատման",
    "Acknowledged by {name} at {time}, {s} s after alert": "Հաստատեց {name}-ը {time}-ին, ահազանգից {s} վ անց",
    "Already acknowledged": "Արդեն հաստատված է",
    "No open incident": "Բաց միջադեպ չկա",
    "No connection, try again": "Կապ չկա, փորձեք կրկին",
    "sending…": "ուղարկվում է…",
    "not sent": "չի ուղարկվել",
    "Load": "Բեռնվածություն",
    "Electricity": "Էլեկտրաէներգիա",
    "NORMAL": "ՆՈՐՄԱԼ",
    "UNKNOWN": "ԱՆՀԱՅՏ",
    "ON": "ՄԻԱՑՎԱԾ",
    "OFF": "ԱՆՋԱՏՎԱԾ",
    "since {time} ({dur})": "{time}-ից ({dur})",
    "state unknown": "վիճակն անհայտ է",
    "state unknown · last known: {v}": "վիճակն անհայտ է · վերջինը՝ {v}",
    "Gateway input: di1 = {v}": "Գեյթվեյի մուտք՝ di1 = {v}",
    "light on": "լույսը միացված",
    "light off": "լույսը անջատված",
    "Load, last 10 minutes": "Բեռնվածություն, վերջին 10 րոպե",
    "Electricity, last 10 minutes": "Էլեկտրաէներգիա, վերջին 10 րոպե",
    "On": "Միացված",
    "Off": "Անջատված",
    "Simulator is on air": "Սիմուլյատորը եթերում է",
    "DI bridge online": "Գեյթվեյի կապը առցանց է",
    "DI bridge OFFLINE": "Գեյթվեյի կապը ԱՆՋԱՏՎԱԾ է",
    "No data yet": "Տվյալներ դեռ չկան",
    "Updated just now": "Թարմացվել է հենց հիմա",
    "Updated {s} s ago": "Թարմացվել է {s} վ առաջ",
    "Events": "Իրադարձություններ",
    "No events yet.": "Իրադարձություններ դեռ չկան։",
    "Normal operation": "Նորմալ աշխատանք",
    "There is a problem: the substation is overloaded": "Խնդիր կա. ենթակայանը գերբեռնված է",
    "No data from gateway": "Գեյթվեյից տվյալներ չկան",
    "Supplying electricity": "Էլեկտրաէներգիան մատակարարվում է",
    "There is a problem: the substation is not providing electricity": "Խնդիր կա. ենթակայանը էլեկտրաէներգիա չի մատակարարում",
    "Reconnecting in {s} s…": "Վերամիացում {s} վ-ից…",
    "Can't reach the server. Retrying…": "Սերվերը հասանելի չէ։ Կրկին փորձում ենք…",
    "lasted {d}": "տևեց {d}",
    "ongoing": "ընթացքում",
    "alert in {s} s": "ահազանգ {s} վ-ում",
    "ack {name} ({s} s)": "հաստատեց {name} ({s} վ)",
    "email to {n}": "նամակ {n} հասցեի",
    "SMS to {n}": "SMS {n} համարի",
    "Power": "Հզորություն",
    "Current": "Հոսանք",
    "Voltage": "Լարում",
    "Power factor": "Հզորության գործակից",
    "Frequency": "Հաճախություն",
    "Power, last 2 minutes": "Հզորություն, վերջին 2 րոպե",
    "Alarm": "Ահազանգ",
    "SIMULATION": "ՍԻՄՈՒԼՅԱՑԻԱ",
    "Back to all substations": "Վերադառնալ բոլոր ենթակայաններին",

    "Unusual: something extra is drawing power": "Անսովոր. ինչ-որ լրացուցիչ բան է էներգիա սպառում",
    "Nothing switched on": "Ոչինչ միացված չէ",
    "Normal use": "Նորմալ սպառում",
    "Electricity OFF": "Էլեկտրաէներգիա ՉԿԱ",
    "Electricity ON": "Էլեկտրաէներգիա ԿԱ",
    "UNUSUAL · POWER SPIKE": "ԱՆՍՈՎՈՐ · ՀԶՈՐՈՒԹՅԱՆ ԹՌԻՉՔ",
    "−10 min": "−10 րոպե",
    "now": "հիմա",
    "Send test SMS": "Ուղարկել փորձնական SMS",
    "Send test email": "Ուղարկել փորձնական նամակ",
    "Want the SMS on this phone?": "Ուզո՞ւմ եք SMS ստանալ այս հեռախոսին",
    "Want the alert emails?": "Ուզո՞ւմ եք ահազանգեր ստանալ էլ. փոստով",
    "Switch → alert": "Անջատիչ → ահազանգ",
    "Overload in progress": "Գերբեռնումը շարունակվում է",
    "Last incident · ended {time} · lasted {d}": "Վերջին միջադեպը · ավարտվեց {time}-ին · տևեց {d}",
    "Already back to normal": "Արդեն վերադարձել է նորմալ վիճակի",
    "Not sent: the same people were alerted less than {c} s earlier (cooldown)": "Չի ուղարկվել. նույն մարդիկ ծանուցվել էին {c} վ-ից պակաս առաջ (դադար)",
    "Not sent: daily limit per address reached": "Չի ուղարկվել. հասցեի օրական սահմանաչափը սպառված է",
    "Not sent: hourly limit reached": "Չի ուղարկվել. ժամային սահմանաչափը սպառված է",
    "Not sent: sending failed": "Չի ուղարկվել. ուղարկումը ձախողվեց",
    "Not sent: alerts are switched off": "Չի ուղարկվել. ահազանգերն անջատված են",
    "Not sent: nobody was signed up": "Չի ուղարկվել. գրանցված մարդ չկար",
    // analytics page
    "Last hour": "Վերջին ժամ",
    "6 hours": "6 ժամ",
    "24 hours": "24 ժամ",
    "7 days": "7 օր",
    "30 days": "30 օր",
    "From": "Սկսած",
    "To": "Մինչև",
    "Apply": "Կիրառել",
    "Download CSV": "Ներբեռնել CSV",
    "Print / save as PDF": "Տպել / պահել PDF",
    "Times in {tz}": "Ժամերը՝ {tz}",
    "Incidents": "Միջադեպեր",
    "Alarm time": "Ահազանգի տևողություն",
    "minutes in overload": "րոպե գերբեռնման մեջ",
    "Uptime": "Անխափան աշխատանք",
    "time with data and no alarm": "տվյալներով և առանց ահազանգի ժամանակ",
    "Data availability": "Տվյալների հասանելիություն",
    "time the gateway was reporting": "ժամանակ, երբ գեյթվեյը տվյալներ էր ուղարկում",
    "average, includes 3 s safety hold": "միջինը, ներառյալ 3 վ ապահովիչ սպասումը",
    "Switch → email sent": "Անջատիչ → նամակն ուղարկված",
    "Switch → SMS sent": "Անջատիչ → SMS ուղարկված",
    "average": "միջինը",
    "Time to acknowledge": "Հաստատման ժամանակ",
    "average, after the alarm": "միջինը, ահազանգից հետո",
    "State over time": "Վիճակը ժամանակի ընթացքում",
    "Before monitoring": "Մինչ վերահսկումը",
    "Start": "Սկիզբ",
    "End": "Ավարտ",
    "Duration": "Տևողություն",
    "Notified": "Ծանուցվել են",
    "Acknowledged": "Հաստատվել է",
    "Loading…": "Բեռնվում է…",
    "No incidents in this window.": "Այս ժամանակահատվածում միջադեպեր չկան։",
    "none in this window": "այս ժամանակահատվածում չկան",
    "{a} of {n} acknowledged": "{n}-ից {a}-ը հաստատված",
    "{n} started earlier": "{n}-ը սկսվել է ավելի վաղ",
    "started before this range": "սկսվել է այս ժամանակահատվածից առաջ",
    "{s} after alarm": "ահազանգից {s} անց",
    "Could not load analytics. Is the live demo enabled?": "Չհաջողվեց բեռնել վերլուծությունը։",
    "Generated {time}": "Ստեղծվել է {time}",
    "On/off input: light on = overload": "Մուտք՝ լույսը միացված = գերբեռնում",
    "On/off input: off = outage": "Մուտք՝ անջատված = անջատում",
    "Energy meter": "Էներգիայի հաշվիչ",
    "How are these numbers calculated?": "Ինչպե՞ս են հաշվարկվում այս թվերը",
    "Every overload (red block on the bar) inside the chosen time range, the same rows as the table. One that began earlier but was still going is included and marked “started earlier”.": "Ընտրված ժամանակահատվածի բոլոր գերբեռնումները (գծի կարմիր հատվածները)՝ նույնը, ինչ աղյուսակում։ Ավելի վաղ սկսվածն էլ է ներառված և նշված։",
    "Total minutes in overload (red) inside the range; one still going counts up to now.": "Գերբեռնման (կարմիր) ընդհանուր րոպեները ժամանակահատվածում. ընթացիկը հաշվվում է մինչև հիմա։",
    "Share of the time with data that had no overload. Grey (no data) time is left out.": "Տվյալներով ժամանակի այն մասը, երբ գերբեռնում չի եղել։ Մոխրագույն (տվյալ չկա) ժամանակը չի հաշվվում։",
    "Share of the monitored time in which the gateway was sending data.": "Վերահսկվող ժամանակի այն մասը, երբ գեյթվեյը տվյալներ էր ուղարկում։",
    "From the light switching on to the red alarm on screen. Includes the 3 s hold that ignores flicker.": "Լույսը միացնելուց մինչև էկրանին կարմիր ահազանգը։ Ներառում է 3 վ սպասումը, որն անտեսում է թարթումը։",
    "From the light switching on to the first alert accepted for delivery.": "Լույսը միացնելուց մինչև առաջին ահազանգի ուղարկումը։",
    "From the alarm on screen to someone pressing “I'm on it”.": "Էկրանի ահազանգից մինչև «Զբաղվում եմ» սեղմելը։",
    "Overload incidents": "Գերբեռնման միջադեպեր",
  };

  const KEY = "gbLang";
  let lang = "en";
  try { lang = localStorage.getItem(KEY) || ""; } catch (e) { lang = ""; }
  if (lang !== "en" && lang !== "hy") lang = (navigator.language || "").toLowerCase().startsWith("hy") ? "hy" : "en";

  function t(en, vars) {
    let s = (lang === "hy" && HY[en]) || en;
    if (vars) s = s.replace(/\{(\w+)\}/g, (_, k) => (vars[k] ?? ""));
    return s;
  }
  function applyI18n(root) {
    (root || document).querySelectorAll("[data-i18n]").forEach(el => {
      if (el.dataset.en == null) el.dataset.en = el.textContent.trim();
      el.textContent = t(el.dataset.en);
    });
    for (const [attr, name] of [["i18nPh", "placeholder"], ["i18nTitle", "title"], ["i18nAria", "aria-label"]]) {
      const sel = `[data-${attr.replace(/[A-Z]/g, c => "-" + c.toLowerCase())}]`;
      (root || document).querySelectorAll(sel).forEach(el => el.setAttribute(name, t(el.dataset[attr])));
    }
  }
  const GLOBE = `<svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="9.5"/><path d="M2.5 12h19M12 2.5c2.6 2.8 4 6 4 9.5s-1.4 6.7-4 9.5c-2.6-2.8-4-6-4-9.5s1.4-6.7 4-9.5z"/></svg>`;
  function mount(slot) {
    if (slot.querySelector(".lang-toggle")) return;
    const d = document.createElement("div");
    d.className = "lang-toggle";
    d.setAttribute("role", "group");
    d.setAttribute("aria-label", "Language / Լեզու");
    d.innerHTML = `${GLOBE}<button type="button" data-set-lang="en">EN</button><button type="button" data-set-lang="hy" lang="hy">ՀՅ</button>`;
    d.addEventListener("click", ev => { const b = ev.target.closest("[data-set-lang]"); if (b) setLang(b.dataset.setLang); });
    slot.appendChild(d);
  }
  function sync() {
    document.documentElement.lang = lang;
    document.querySelectorAll("[data-set-lang]").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.setLang === lang)));
  }
  function setLang(l) {
    if (l !== "en" && l !== "hy") return;
    lang = l; window.LANG = l;
    try { localStorage.setItem(KEY, l); } catch (e) {}
    sync(); applyI18n();
    if (window.applyAlertChannel && window.ALERT_CHANNEL) window.applyAlertChannel(window.ALERT_CHANNEL);
    window.dispatchEvent(new CustomEvent("langchange", { detail: l }));
  }
  window.LANG = lang; window.t = t; window.applyI18n = applyI18n; window.setLang = setLang;
  function init() {
    document.querySelectorAll(".topnav, [data-lang-slot]").forEach(mount);
    sync(); applyI18n();
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();
