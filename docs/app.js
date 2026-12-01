// TrailMate website: chat + voice with the agent, live agent steps, and the adventure catalogue.
(() => {
  const API = (window.TRAILMATE_API || "").replace(/\/$/, "");
  const $ = s => document.querySelector(s);
  const log = $("#log"), steps = $("#steps"), input = $("#q"), status = $("#status");
  const sendBtn = document.querySelector(".send"), micBtn = $("#mic"), speakBox = $("#speak");
  let sessionId = sessionStorage.getItem("tm_session") || null;
  let lang = "en", busy = false, catalogue = [];
  const CHIPS = {
    en: ["Paragliding near Ahmedabad this month", "Snow trek in March for 4 people", "Scuba for a beginner, under ₹5,000"],
    hi: ["अहमदाबाद के पास पैराग्लाइडिंग", "मार्च में 4 लोगों के लिए बर्फ़ वाला ट्रेक", "₹5,000 से कम में शुरुआती स्कूबा"],
  };
  const HELLO = {
    en: "Hi, I'm TrailMate. Tell me what kind of thrill you want, where you're starting from and when. I'll find it, price it and hold a slot. You'll be asked to sign in before your first message.",
    hi: "नमस्ते, मैं TrailMate हूँ। बताइए कैसा रोमांच चाहिए, आप कहाँ से आएँगे और कब। मैं ढूँढकर दाम बताऊँगा और स्लॉट होल्ड करूँगा। पहला मैसेज भेजने से पहले साइन इन करना होगा।",
  };
  const rupees = n => "₹" + Number(n).toLocaleString("en-IN");
  const esc = s => String(s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  // ---------- is the backend awake? (free hosting sleeps) ----------
  async function health(tries = 0) {
    try {
      const r = await fetch(API + "/api/health", { cache: "no-store" });
      const j = await r.json();
      status.textContent = j.ai ? "Agent online" : "AI key missing on server";
      status.className = "status " + (j.ai ? "on" : "off");
    } catch {
      status.textContent = tries ? "Waking the agent (free server, up to a minute)" : "Connecting";
      status.className = "status";
      if (tries >= 8) { status.textContent = "Agent offline, retrying"; status.className = "status off"; }
      setTimeout(() => health(tries + 1), tries < 8 ? 8000 : 20000);   // keep trying: a redeploy can take a few minutes
    }
  }

  // ---------- accounts: sign up / log in, token kept in this browser ----------
  const store = { get: k => { try { return localStorage.getItem(k); } catch { return null; } },
                  set: (k, v) => { try { v == null ? localStorage.removeItem(k) : localStorage.setItem(k, v); } catch {} } };
  let token = store.get("tm_token"), user = null, pending = null, mode = "signup";
  const authDlg = $("#auth"), meDlg = $("#me"), form = $("#auth-form"), acctBtn = $("#account");
  const F = n => form.elements.namedItem(n);
  const authHeaders = () => token ? { Authorization: "Bearer " + token } : {};
  const firstName = n => String(n || "").trim().split(/\s+/)[0];
  function setUser(u) {
    user = u;
    acctBtn.querySelector("span").textContent = u ? "Hi, " + firstName(u.name) : "Sign in";
  }
  function setMode(m) {
    mode = m;
    form.classList.toggle("auth-mode-login", m === "login");
    form.querySelectorAll(".seg button").forEach(b => b.setAttribute("aria-pressed", b.dataset.mode === m));
    $("#auth-title").textContent = m === "login" ? "Welcome back" : "Create your TrailMate account";
    form.querySelector("[type=submit] span").textContent = m === "login" ? "Log in" : "Create account";
    F("password").autocomplete = m === "login" ? "current-password" : "new-password";
    form.querySelector(".err").textContent = "";
  }
  function openAuth(m = "signup") { setMode(m); authDlg.showModal(); (m === "login" ? F("phone") : F("name")).focus(); }
  async function api(path, opts = {}) {
    const r = await fetch(API + path, { ...opts, headers: { "Content-Type": "application/json", ...authHeaders(), ...(opts.headers || {}) } });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) { const e = new Error(j.detail || `Error ${r.status}`); e.status = r.status; throw e; }
    return j;
  }
  form.querySelector(".seg").addEventListener("click", e => { const b = e.target.closest("button"); if (b) setMode(b.dataset.mode); });
  form.addEventListener("submit", async e => {
    e.preventDefault();
    const btn = form.querySelector("[type=submit]"), err = form.querySelector(".err");
    const body = mode === "login"
      ? { phone: F("phone").value, password: F("password").value }
      : { name: F("name").value, phone: F("phone").value, email: F("email").value, password: F("password").value, consent_call: F("consent_call").checked };
    btn.disabled = true; err.textContent = "";
    try {
      const out = await api("/api/auth/" + mode, { method: "POST", body: JSON.stringify(body) });
      token = out.token; store.set("tm_token", token); setUser(out.user);
      form.reset(); authDlg.close();
      add(`Signed in as ${out.user.name}. ${pending ? "" : "What adventure are you planning?"}`, "bot");
      if (pending) { const t = pending; pending = null; ask(t); }
    } catch (x) {
      err.textContent = x instanceof TypeError ? "Can't reach the server. It may be waking up; try again in 30 seconds." : x.message;
    } finally { btn.disabled = false; }
  });
  document.querySelectorAll("[data-close]").forEach(b => b.addEventListener("click", () => b.closest("dialog").close()));
  acctBtn.addEventListener("click", () => {
    if (!user) return openAuth("signup");
    $("#me-info").textContent = `${user.name}, mobile ${user.phone}${user.email ? ", " + user.email : ""}. Member since ${user.since}.`;
    $("#me-consent").checked = user.consent_call;
    meDlg.querySelector(".err").textContent = "";
    $("#delete").classList.remove("armed"); $("#delete span").textContent = "Delete my data";
    meDlg.showModal();
  });
  $("#me-consent").addEventListener("change", async e => {
    try { setUser(await api("/api/me/consent", { method: "POST", body: JSON.stringify({ consent_call: e.target.checked }) })); }
    catch (x) { e.target.checked = !e.target.checked; meDlg.querySelector(".err").textContent = x.message; }
  });
  function signOut() { token = null; store.set("tm_token", null); setUser(null); sessionId = null; sessionStorage.removeItem("tm_session"); }
  $("#logout").addEventListener("click", async () => {
    await api("/api/auth/logout", { method: "POST" }).catch(() => {});
    signOut(); meDlg.close(); add("You're logged out.", "bot");
  });
  $("#delete").addEventListener("click", async e => {
    const b = e.currentTarget;
    if (!b.classList.contains("armed")) { b.classList.add("armed"); b.querySelector("span").textContent = "Tap again to delete for good"; return; }
    try { await api("/api/me", { method: "DELETE" }); signOut(); meDlg.close(); add("Your account, chats and bookings have been deleted.", "bot"); }
    catch (x) { meDlg.querySelector(".err").textContent = x.message; }
  });
  async function restore() {
    if (!token) return setUser(null);
    try { setUser(await api("/api/me")); }
    catch (x) { if (x.status === 401) { token = null; store.set("tm_token", null); } setUser(null); }
  }

  // ---------- chat ----------
  function add(text, who, extra = "") {
    const li = document.createElement("li");
    li.className = "msg " + who;
    li.innerHTML = esc(text) + extra;
    log.appendChild(li);
    log.scrollTop = log.scrollHeight;
    return li;
  }

  function showSteps(list) {
    if (!list.length) return;
    if (steps.querySelector(".empty")) steps.innerHTML = "";
    list.forEach(s => {
      const li = document.createElement("li");
      li.innerHTML = `<div><strong>${esc(s.label)}</strong><span>${esc(s.detail)}</span></div>`;
      steps.appendChild(li);
    });
    window.trail?.step(list.length);
  }

  async function ask(text) {
    text = text.trim();
    if (!text || busy) return;
    if (!user) { pending = text; openAuth(token ? "login" : "signup"); return; }
    busy = true; sendBtn.disabled = true;
    add(text, "me");
    input.value = "";
    const wait = add(lang === "hi" ? "सोच रहा हूँ…" : "Checking the trails…", "bot typing");
    try {
      const r = await fetch(API + "/api/chat", {
        method: "POST", headers: { "Content-Type": "application/json", ...authHeaders() },
        body: JSON.stringify({ message: text, session_id: sessionId, lang }),
      });
      const j = await r.json().catch(() => ({}));
      wait.remove();
      if (r.status === 401) { signOut(); pending = text; openAuth("login"); return; }
      if (!r.ok) throw new Error(j.detail || `The agent returned an error (${r.status}).`);
      sessionId = j.session_id; sessionStorage.setItem("tm_session", sessionId);
      let extra = "";
      if (j.cards?.length) {
        extra += `<div class="mini">${j.cards.map(c =>
          `<div><span>${esc(c.name)}, ${esc(c.place)}</span><b>${rupees(c.price)}</b></div>`).join("")}</div>`;
      }
      if (j.lead) {
        const L = j.lead;
        extra += `<div class="leadcard"><b>Slot on hold</b>, booking #${L.lead_id}: ${esc(L.activity)}${L.travel_date ? " on " + esc(niceDate(L.travel_date)) : ""}.
          Total ${rupees(L.total)}. Pay ${rupees(L.advance)} advance by ${esc(L.hold_until)} to confirm; the rest is paid at the spot.
          <button type="button" class="btn primary pay" data-lead="${L.lead_id}"><span>Pay ${rupees(L.advance)} advance</span></button></div>`;
      }
      const li = add(j.reply, "bot", extra);
      if (j.ui?.pick_date) li.appendChild(calendar(j.ui.pick_date));
      if (j.ui?.confirm) li.appendChild(confirmRow(j.ui.confirm));
      showSteps(j.steps || []);
      speak(j.reply);
    } catch (e) {
      wait.remove();
      const msg = e instanceof TypeError
        ? "Can't reach the agent. It may be waking up on the free server; try again in 30 seconds."
        : e.message;
      add(msg, "bot err");
    } finally {
      busy = false; sendBtn.disabled = false; input.focus();
    }
  }

  $("#ask").addEventListener("submit", e => { e.preventDefault(); ask(input.value); });
  $("#chips").addEventListener("click", e => { if (e.target.matches("button")) ask(e.target.textContent); });

  document.querySelectorAll(".lang button").forEach(b => b.addEventListener("click", () => {
    lang = b.dataset.lang;
    document.querySelectorAll(".lang button").forEach(x => x.setAttribute("aria-pressed", x === b));
    input.placeholder = lang === "hi" ? "दिल्ली के पास राफ्टिंग, 3 लोग, अगले शनिवार" : "Rafting near Delhi for 3 next Saturday";
    $("#chips").innerHTML = CHIPS[lang].map(t => `<button type="button">${t}</button>`).join("");
    const hello = $("#log .msg.bot");
    if (hello && $("#log").children.length === 1) hello.textContent = HELLO[lang];
  }));

  // ---------- calendar, confirm buttons and the advance payment ----------
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const iso = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const niceDate = s => { const d = new Date(s + "T00:00:00"); return isNaN(d) ? s : d.toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short", year: "numeric" }); };
  function calendar(o) {
    // o: {activity, months: [1..12 in season], today: "YYYY-MM-DD"}
    const today = new Date((o.today || iso(new Date())) + "T00:00:00");
    const inSeason = m => o.months.includes(m + 1);
    let view = new Date(today.getFullYear(), today.getMonth(), 1);
    for (let k = 0; k < 12 && !inSeason(view.getMonth()); k++) view = new Date(view.getFullYear(), view.getMonth() + 1, 1);
    const first = new Date(today.getFullYear(), today.getMonth(), 1), last = new Date(today.getFullYear() + 1, today.getMonth(), 1);
    const el = document.createElement("div");
    el.className = "cal";
    const draw = () => {
      const y = view.getFullYear(), m = view.getMonth(), open = inSeason(m);
      const lead = (new Date(y, m, 1).getDay() + 6) % 7, days = new Date(y, m + 1, 0).getDate();
      let cells = "";
      for (let i = 0; i < lead; i++) cells += "<span></span>";
      for (let d = 1; d <= days; d++) {
        const dt = new Date(y, m, d), ok = open && dt > today;
        cells += `<button type="button" data-d="${iso(dt)}" ${ok ? "" : "disabled"} class="${open ? "" : "off"}">${d}</button>`;
      }
      el.innerHTML = `<div class="cal-head"><button type="button" class="nav" data-step="-1" ${view <= first ? "disabled" : ""} aria-label="Previous month">‹</button>
        <strong>${MONTHS[m]} ${y}</strong><button type="button" class="nav" data-step="1" ${view >= last ? "disabled" : ""} aria-label="Next month">›</button></div>
        <div class="cal-week"><span>Mo</span><span>Tu</span><span>We</span><span>Th</span><span>Fr</span><span>Sa</span><span>Su</span></div>
        <div class="cal-grid">${cells}</div>
        <p class="cal-note">${open ? "Pick a date for " + esc(o.activity) + "." : esc(o.activity) + " doesn't run in " + MONTHS[m] + "."} Season: ${o.months.map(x => MONTHS[x - 1]).join(", ")}.</p>`;
    };
    el.addEventListener("click", e => {
      const b = e.target.closest("button");
      if (!b || b.disabled) return;
      if (b.dataset.step) { view = new Date(view.getFullYear(), view.getMonth() + Number(b.dataset.step), 1); draw(); return; }
      el.querySelectorAll(".cal-grid button").forEach(x => x.disabled = true);
      b.classList.add("picked");
      ask((lang === "hi" ? "मेरी तारीख " : "My date is ") + niceDate(b.dataset.d) + ` (${b.dataset.d})`);
    });
    draw();
    return el;
  }
  function confirmRow(c) {
    const row = document.createElement("div");
    row.className = "actions";
    row.innerHTML = `<button type="button" class="btn primary" data-act="yes"><span>Confirm and hold · ${rupees(c.total)}</span></button>
      <button type="button" class="btn ghost" data-act="date"><span>Change date</span></button>
      <button type="button" class="btn ghost" data-act="no"><span>Not now</span></button>`;
    row.addEventListener("click", e => {
      const b = e.target.closest("button");
      if (!b) return;
      row.querySelectorAll("button").forEach(x => x.disabled = true);
      if (b.dataset.act === "yes") ask(`Yes, confirm ${c.activity} for ${c.people} on ${niceDate(c.travel_date)} (${c.travel_date}). Hold it.`);
      else if (b.dataset.act === "no") ask("Not now, thanks.");
      else row.after(calendar({ activity: c.activity, months: c.months }));
    });
    return row;
  }
  const payDlg = $("#pay");
  let paying = null;
  $("#log").addEventListener("click", e => { const b = e.target.closest(".pay"); if (b && !b.disabled) startPay(Number(b.dataset.lead), b); });
  async function startPay(leadId, btn) {
    btn.disabled = true;
    try {
      const s = await api("/api/pay/start", { method: "POST", body: JSON.stringify({ lead_id: leadId, session_id: sessionId }) });
      if (s.mode === "razorpay") {
        await loadScript("https://checkout.razorpay.com/v1/checkout.js");
        new window.Razorpay({ key: s.key_id, order_id: s.order_id, amount: s.amount * 100, currency: s.currency, name: "TrailMate",
          description: `Advance for ${s.activity}`, prefill: s.prefill, theme: { color: "#ff8a4c" },
          handler: r => finishPay(leadId, btn, r), modal: { ondismiss: () => { btn.disabled = false; } } }).open();
      } else {
        paying = { leadId, btn };
        $("#pay-rows").innerHTML = [["Activity", s.activity], ["Date", niceDate(s.travel_date)], ["People", s.people],
          ["Total", rupees(s.total)], ["Pay now (advance)", rupees(s.amount)], ["Pay at the spot", rupees(s.total - s.amount)]]
          .map(([k, v]) => `<div><dt>${k}</dt><dd>${esc(v)}</dd></div>`).join("");
        $("#pay-go span").textContent = `Pay ${rupees(s.amount)} (demo)`;
        payDlg.querySelector(".err").textContent = "";
        payDlg.showModal();
      }
    } catch (x) { add(x.message, "bot err"); btn.disabled = false; }
  }
  $("#pay-go").addEventListener("click", async e => {
    if (!paying) return;
    e.currentTarget.disabled = true;
    try { await finishPay(paying.leadId, paying.btn, {}); payDlg.close(); }
    catch (x) { payDlg.querySelector(".err").textContent = x.message; }
    finally { e.currentTarget.disabled = false; }
  });
  payDlg.addEventListener("close", () => { if (paying && !paying.btn.classList.contains("done")) paying.btn.disabled = false; paying = null; });
  async function finishPay(leadId, btn, r) {
    const out = await api("/api/pay/confirm", { method: "POST", body: JSON.stringify({ lead_id: leadId, session_id: sessionId, ...r }) });
    btn.classList.add("done");
    btn.closest(".leadcard").classList.add("paid");
    btn.outerHTML = `<span class="paid-badge">Paid ${rupees(out.paid)} · booking confirmed</span>`;
    add(out.message + (out.demo ? " (Demo payment: no real money moved.)" : ""), "bot");
  }
  const loadScript = src => new Promise((ok, fail) => {
    if (document.querySelector(`script[src="${src}"]`)) return ok();
    const s = document.createElement("script"); s.src = src; s.onload = ok; s.onerror = () => fail(new Error("Couldn't load the payment window. Check your connection."));
    document.head.appendChild(s);
  });

  // ---------- voice: browser speech-to-text and text-to-speech ----------
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  let rec = null;
  if (!SR) { micBtn.title = "Voice needs Chrome or Edge"; micBtn.disabled = true; micBtn.style.opacity = 0.4; }
  micBtn.addEventListener("click", () => {
    if (!SR) return;
    if (rec) { rec.stop(); return; }
    rec = new SR();
    rec.lang = lang === "hi" ? "hi-IN" : "en-IN";
    rec.interimResults = true;
    micBtn.classList.add("live");
    speakBox.checked = true;                 // talking to it? it should talk back
    rec.onresult = e => {
      const t = Array.from(e.results).map(r => r[0].transcript).join(" ");
      input.value = t;
      if (e.results[e.results.length - 1].isFinal) ask(t);
    };
    rec.onerror = e => add(e.error === "not-allowed" ? "Allow the microphone in your browser to talk to TrailMate." : "I didn't catch that. Try again.", "bot err");
    rec.onend = () => { micBtn.classList.remove("live"); rec = null; };
    rec.start();
  });

  function speak(text) {
    if (!speakBox.checked || !window.speechSynthesis) return;
    speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(text);
    u.lang = lang === "hi" ? "hi-IN" : "en-IN";
    const v = speechSynthesis.getVoices().find(v => v.lang === u.lang) || speechSynthesis.getVoices().find(v => v.lang.startsWith(lang));
    if (v) u.voice = v;
    speechSynthesis.speak(u);
  }

  // ---------- catalogue: 3D tilt cards with a mountain-ridge illustration per card ----------
  const HUES = ["#5ee6d0", "#7aa2ff", "#ffb547", "#ff6b4a", "#c58bff", "#8ee07a", "#ff8fb1", "#4cc9f0"];
  let cats = [];
  const hueOf = c => HUES[Math.max(0, cats.indexOf(c)) % HUES.length];
  const ridge = (seed, base, amp, n) => {
    let d = `M0 128 L0 ${base}`;
    for (let i = 0; i <= n; i++) {
      const y = base - amp * Math.abs(Math.sin(seed * 1.7 + i * 1.3) + 0.5 * Math.sin(seed * 0.9 + i * 2.7));
      d += ` L${(i * 300 / n).toFixed(1)} ${y.toFixed(1)}`;
    }
    return d + " L300 128 Z";
  };
  const art = (i, seed, hue, a) => {
    const p = window.PHOTOS?.[a.id];
    if (p) return `<div class="art"><img loading="lazy" decoding="async" src="${window.photoUrl(p[0], 640)}" srcset="${window.photoUrl(p[0], 480)} 480w, ${window.photoUrl(p[0], 800)} 800w" sizes="(max-width: 640px) 100vw, 300px" alt="${esc(p[3])}">
      <a class="credit" href="https://unsplash.com/photos/${p[2]}" target="_blank" rel="noopener">Photo: ${esc(p[1])}, Unsplash</a></div>`;
    return svgArt(i, seed, hue);
  };
  const svgArt = (i, seed, hue) => `<div class="art"><svg viewBox="0 0 300 128" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
    <defs><linearGradient id="sky${i}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${hue}" stop-opacity=".38"/><stop offset="1" stop-color="#0b0f2a" stop-opacity="0"/></linearGradient>
    <radialGradient id="sun${i}"><stop offset="0" stop-color="#fff"/><stop offset=".35" stop-color="${hue}"/><stop offset="1" stop-color="${hue}" stop-opacity="0"/></radialGradient></defs>
    <rect width="300" height="128" fill="url(#sky${i})"/>
    <circle cx="${200 + (seed % 70)}" cy="${34 + (seed % 18)}" r="34" fill="url(#sun${i})" opacity=".85"/>
    <path d="${ridge(seed, 78, 40, 7)}" fill="${hue}" opacity=".28"/>
    <path d="${ridge(seed + 3, 98, 34, 9)}" fill="#26215e" stroke="${hue}" stroke-opacity=".55" stroke-width="1.2"/>
    <path d="${ridge(seed + 7, 120, 18, 12)}" fill="#0d1130"/></svg></div>`;
  function render(list) {
    $("#grid").innerHTML = list.map((a, i) => `<li class="adv glass" style="--hue:${hueOf(a.category)};animation-delay:${Math.min(i, 12) * 45}ms">${art(i, i * 7 + a.price % 13, hueOf(a.category), a)}
      <span class="cat">${esc(a.category)}</span><h3>${esc(a.name)}</h3>
      <p class="place">${esc(a.place)}, ${esc(a.state)}</p>
      <dl><dt>Season</dt><dd>${esc(a.season)}</dd><dt>Duration</dt><dd>${esc(a.duration)}</dd>
      <dt>Level</dt><dd>${esc(a.difficulty)}${a.min_age ? `, age ${a.min_age}+` : ""}</dd></dl>
      <div class="price">${rupees(a.price)} <small>per person</small></div>
      <button type="button" class="btn ghost" data-ask="Tell me about ${esc(a.name)} at ${esc(a.place)} and give me a quote for 2 people"><span>Ask the agent</span></button></li>`).join("");
  }
  // pointer tilt + glare (skipped on touch screens and for reduced motion)
  const canTilt = matchMedia("(hover: hover) and (pointer: fine)").matches && !matchMedia("(prefers-reduced-motion: reduce)").matches;
  let tilted = null;
  const untilt = c => { if (!c) return; c.classList.remove("tilting"); c.style.setProperty("--rx", "0deg"); c.style.setProperty("--ry", "0deg"); };
  if (canTilt) {
    $("#grid").addEventListener("pointermove", e => {
      const c = e.target.closest(".adv");
      if (c !== tilted) { untilt(tilted); tilted = c; }
      if (!c) return;
      const r = c.getBoundingClientRect(), x = (e.clientX - r.left) / r.width, y = (e.clientY - r.top) / r.height;
      c.classList.add("tilting");
      c.style.setProperty("--ry", ((x - 0.5) * 14).toFixed(2) + "deg");
      c.style.setProperty("--rx", ((0.5 - y) * 12).toFixed(2) + "deg");
      c.style.setProperty("--mx", (x * 100).toFixed(1) + "%");
      c.style.setProperty("--my", (y * 100).toFixed(1) + "%");
    });
    $("#grid").addEventListener("pointerleave", () => { untilt(tilted); tilted = null; });
  }
  async function loadCatalogue() {
    try {
      catalogue = await (await fetch(API + "/api/activities")).json();
    } catch {
      catalogue = await (await fetch("activities.json")).json().catch(() => []);
    }
    cats = [...new Set(catalogue.map(a => a.category))];
    $("#filters").innerHTML = ["All", ...cats].map((c, i) => `<button type="button" aria-pressed="${!i}">${esc(c)}</button>`).join("");
    render(catalogue);
  }
  $("#filters").addEventListener("click", e => {
    if (!e.target.matches("button")) return;
    document.querySelectorAll("#filters button").forEach(b => b.setAttribute("aria-pressed", b === e.target));
    const c = e.target.textContent;
    render(c === "All" ? catalogue : catalogue.filter(a => a.category === c));
  });
  $("#grid").addEventListener("click", e => {
    const q = e.target.closest("[data-ask]")?.dataset.ask;
    if (q) { document.getElementById("console").scrollIntoView({ behavior: "smooth" }); ask(q); }
  });

  // hero photo parallax: the mountain shifts a few pixels against the pointer for depth
  const heroImg = $("#hero-img"), hero = document.querySelector(".hero");
  if (heroImg && canTilt) hero.addEventListener("pointermove", e => {
    const r = hero.getBoundingClientRect();
    heroImg.style.setProperty("--px", ((0.5 - (e.clientX - r.left) / r.width) * 22).toFixed(1) + "px");
    heroImg.style.setProperty("--py", ((0.5 - (e.clientY - r.top) / r.height) * 14).toFixed(1) + "px");
  });

  health();
  restore();
  loadCatalogue();
})();
