// TrailMate website: chat + voice with the agent, live agent steps, and the adventure catalogue.
(() => {
  const API = (window.TRAILMATE_API || "").replace(/\/$/, "");
  const $ = s => document.querySelector(s);
  const log = $("#log"), steps = $("#steps"), input = $("#q"), status = $("#status");
  const sendBtn = document.querySelector(".send"), micBtn = $("#mic"), speakBox = $("#speak");
  let sessionId = sessionStorage.getItem("tm_session") || null;
  let lang = "en", busy = false, catalogue = [];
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
      if (tries < 8) setTimeout(() => health(tries + 1), 8000);
      else { status.textContent = "Agent offline"; status.className = "status off"; }
    }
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
    busy = true; sendBtn.disabled = true;
    add(text, "me");
    input.value = "";
    const wait = add(lang === "hi" ? "सोच रहा हूँ…" : "Checking the trails…", "bot typing");
    try {
      const r = await fetch(API + "/api/chat", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: text, session_id: sessionId, lang }),
      });
      const j = await r.json().catch(() => ({}));
      wait.remove();
      if (!r.ok) throw new Error(j.detail || `The agent returned an error (${r.status}).`);
      sessionId = j.session_id; sessionStorage.setItem("tm_session", sessionId);
      let extra = "";
      if (j.cards?.length) {
        extra += `<div class="mini">${j.cards.map(c =>
          `<div><span>${esc(c.name)}, ${esc(c.place)}</span><b>${rupees(c.price)}</b></div>`).join("")}</div>`;
      }
      if (j.lead) {
        extra += `<div class="leadcard">Booking lead #${j.lead.lead_id} saved as <b>${esc(j.lead.temperature)}</b>, total ${rupees(j.lead.total)}. First follow-up: ${esc(j.lead.followups[0].task.toLowerCase())} at ${esc(j.lead.followups[0].due)}.</div>`;
        window.trail?.summit();
      }
      add(j.reply, "bot", extra);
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
  }));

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
  loadCatalogue();
})();
