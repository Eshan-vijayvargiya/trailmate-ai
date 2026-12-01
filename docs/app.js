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

  // ---------- catalogue ----------
  const contour = seed => {
    let paths = "";
    for (let i = 0; i < 6; i++) {
      const r = 18 + i * 13, wob = (seed * (i + 3)) % 9;
      paths += `<ellipse cx="${100 + wob}" cy="${70 - wob / 2}" rx="${r * 1.3}" ry="${r}" fill="none" stroke="${i ? "#2c4763" : "#f3a33b"}" stroke-width="${i ? 1.2 : 2}"/>`;
    }
    return `<svg viewBox="0 0 200 150" aria-hidden="true">${paths}</svg>`;
  };
  function render(list) {
    $("#grid").innerHTML = list.map((a, i) => `<li class="adv">${contour(i + a.price % 7)}
      <span class="cat">${esc(a.category)}</span><h3>${esc(a.name)}</h3>
      <p class="place">${esc(a.place)}, ${esc(a.state)}</p>
      <dl><dt>Season</dt><dd>${esc(a.season)}</dd><dt>Duration</dt><dd>${esc(a.duration)}</dd>
      <dt>Level</dt><dd>${esc(a.difficulty)}${a.min_age ? `, age ${a.min_age}+` : ""}</dd></dl>
      <div class="price">${rupees(a.price)} <small>per person</small></div>
      <button type="button" data-ask="Tell me about ${esc(a.name)} at ${esc(a.place)} and give me a quote for 2 people">Ask the agent</button></li>`).join("");
  }
  async function loadCatalogue() {
    try {
      catalogue = await (await fetch(API + "/api/activities")).json();
    } catch {
      catalogue = await (await fetch("activities.json")).json().catch(() => []);
    }
    const cats = ["All", ...new Set(catalogue.map(a => a.category))];
    $("#filters").innerHTML = cats.map((c, i) => `<button type="button" aria-pressed="${!i}">${esc(c)}</button>`).join("");
    render(catalogue);
  }
  $("#filters").addEventListener("click", e => {
    if (!e.target.matches("button")) return;
    document.querySelectorAll("#filters button").forEach(b => b.setAttribute("aria-pressed", b === e.target));
    const c = e.target.textContent;
    render(c === "All" ? catalogue : catalogue.filter(a => a.category === c));
  });
  $("#grid").addEventListener("click", e => {
    const q = e.target.dataset?.ask;
    if (q) { document.getElementById("console").scrollIntoView({ behavior: "smooth" }); ask(q); }
  });

  health();
  loadCatalogue();
})();
