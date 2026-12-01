# TrailMate AI: an adventure-booking agent you can talk to

**Ask in plain English or Hindi, by chat or by voice: "Paragliding near Ahmedabad for 2 on 13 December".
TrailMate searches 32 adventures, builds a real quote, saves the booking lead, scores it hot, warm or cold,
drafts the WhatsApp message and plans the follow-ups.**

It's an **AI agent**, not just a chatbot: the model decides which tool to use, and plain Python does the work,
so prices and bookings can never be made up.

**Live site:** https://eshan-vijayvargiya.github.io/trailmate-ai/ · **Ops desk:** https://eshan-vijayvargiya.github.io/trailmate-ai/ops.html
(The AI runs on a free server that sleeps; the first message can take about a minute.)

## What it does

| Part | What you see | How it works |
|---|---|---|
| **Chat agent** | Ask for an adventure, get options, a quote and a saved booking | Groq `openai/gpt-oss-20b` with **tool calling**, up to 5 tool rounds per message |
| **Voice agent** | Tap the mic, speak in English or Hindi, hear the reply | Browser speech-to-text and text-to-speech (Web Speech API), free, no extra service |
| **Agent steps** | Every tool the agent used, live, and a trail climbing the 3D mountain | Each tool call is logged and returned to the website |
| **Automation** | Lead scored hot/warm/cold, WhatsApp draft, follow-up plan, daily report | Rules in `tools.py`, results on the **ops desk** |

## How the agent works

```mermaid
flowchart LR
    U[Customer: chat or voice] --> A[Agent loop on Groq]
    A -- "search_activities" --> T1[Catalogue filter: price, month, age, city]
    A -- "make_quote" --> T2[Price x people, 10% group discount from 6, season check]
    A -- "create_lead" --> T3[Validate phone, score lead, follow-ups, WhatsApp draft, save to SQLite]
    T1 & T2 & T3 --> A
    A --> R[Short reply, spoken aloud if voice is on]
    T3 --> O[Ops desk: hot / warm / cold board, follow-ups, daily report]
```

1. The model gets the conversation, a one-line index of the catalogue and the 3 tool descriptions.
2. If it asks for a tool, the backend runs the Python function and sends back the result.
3. This repeats until it replies (max 5 rounds, so it can't loop forever).

**Guardrails:** prices only come from `make_quote`; a lead is only saved after the customer confirms and gives a valid
10-digit Indian mobile; bad tool arguments become an error message the model can fix instead of a crash; phone numbers
are masked on the ops desk; 12 messages a minute per visitor.

**Lead scoring (readable by a sales team):** hot = trip within 30 days and a phone number; warm = phone given and a
later date, or a group of 4+ without a date; cold = no phone or no date. Hot leads get a call-back in 2 hours, others
the next day plus a nudge after 3 days, and everyone with a date gets the packing list 2 days before.

## Design

A topographic-map look: the hero is a live **Three.js** terrain drawn with contour lines; a saffron trail climbs one
waypoint per agent step and plants a flag when the booking is saved. Colours follow the 60-30-10 rule: glacier-night
navy, snowfield white, sunrise saffron for actions, with red, saffron and blue for hot, warm and cold. Type: Big Shoulders
Display (trail-signage headlines) and Instrument Sans. Respects reduced-motion; works on mobile.

## Run it locally

```bash
cd backend
pip install -r requirements.txt
set GROQ_API_KEY=your-key            # macOS/Linux: export GROQ_API_KEY=your-key
uvicorn main:app --reload            # API on http://127.0.0.1:8000  (docs at /docs)
```
Then open `docs/index.html?api=http://127.0.0.1:8000` through any local server, e.g. `python -m http.server` in `docs/`.

**Tests (no key needed):** `python tests/test_agent.py` checks the search filters, the quote maths, phone validation,
lead scoring, and the agent loop with a fake model (tool calls, booking, bad arguments, the 5-round limit).

## Deploy (free)

1. **Backend on Render:** New → Blueprint → this repo (uses `render.yaml`), then add `GROQ_API_KEY` in Environment.
2. **Website on GitHub Pages:** Settings → Pages → Deploy from branch → `main`, folder `/docs`.
3. If Render gives a different address than `https://trailmate-api.onrender.com`, put it in `docs/config.js`.

## Limits and next steps

- The catalogue is a **sample** of 32 real Indian adventures with indicative prices, not live inventory.
- Leads are stored in SQLite on the free server, which resets on redeploy. Next: Postgres or Google Sheets.
- Voice works in Chrome and Edge. Next: real phone calls with Twilio and WhatsApp sending via the WhatsApp Business API.

## Project layout

```
backend/main.py      FastAPI: /api/chat, /api/activities, /api/ops, /api/health
backend/agent.py     the tool-calling loop and the system prompt
backend/tools.py     search, quote, lead saving, scoring, follow-ups, ops report
backend/data/        activities.json (sample catalogue)
docs/                the website: index.html, ops.html, styles.css, app.js, terrain.js (Three.js)
tests/test_agent.py  offline tests with a fake model
```

Built by **Eshan Vijayvargiya**, PGDM (Data Science & Analytics), Narayana Business School:
[LinkedIn](https://www.linkedin.com/in/eshan-vijayvargiya-724584404/) · [GitHub](https://github.com/Eshan-vijayvargiya).
Not affiliated with any travel company.
