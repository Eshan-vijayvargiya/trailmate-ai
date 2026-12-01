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
| **Agent steps** | Every tool the agent used, live | Each tool call is logged and returned to the website |
| **Accounts** | Sign up or log in before chatting; the agent already knows your name and number | Salted PBKDF2 password hashes, random login tokens stored hashed, 5-tries lockout |
| **Dates and seasons** | A calendar in the chat; past dates and off-season dates are refused | Checked in `tools.py`, not left to the model; the calendar greys out off-season months |
| **Booking request** | Confirm with one tap; the agent sends the request and the team calls to confirm and take payment | The agent may never call a request "confirmed" |
| **Call-back list** | Customers who agreed to calls and searched or got a quote but didn't book, with an opening line for each call | Every tool call is logged per customer; ranked quoted > searched > signed up only; full numbers and CSV only with the ops key |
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

Real photos (free under the Unsplash License, credited on each photo) under frosted-glass panels. The hero photo of
the Himalayas settles in on load and shifts slightly with the pointer; adventure cards tilt in 3D with a light glare.
Colours follow the 60-30-10 rule: night navy, glass and snow white, and a sunrise saffron-to-ember gradient only on
things you can click, with red, saffron and blue for hot, warm and cold. Type: Unbounded for headings, Manrope for text.

## Tests

Written test-first for the date, phone, number and follow-up rules. All AI calls are replaced by a scripted
stand-in, so the suite is offline, fast and repeatable.

| Layer | File | What it checks |
|---|---|---|
| Unit | `tests/test_tools.py` | search filters, quotes and group discount, past and off-season dates, phone formats, lead scoring, follow-up times |
| Unit | `tests/test_agent.py` | the tool-calling loop: results fed back, bad tool arguments, round limit, prompt contents, calendar and confirm buttons |
| Unit | `tests/test_accounts.py` | sign-up checks, hashed passwords and tokens, lockout, expiry, consent, delete-my-data, call-back ranking |
| Integration | `tests/test_integration_booking.py` | a whole conversation through agent + tools + database: what gets stored, past dates never booked |
| Integration | `tests/test_integration_api.py` | the HTTP API end to end: auth, booking over 3 turns, ops key, rate limit, errors |
| Integration | `tests/test_integration_ui.py` | the real website in Chromium: sign-in gate, calendar, confirm, Hindi mode, ops unlock |
| End-to-end | `tests/test_e2e_live.py` | the deployed API with the real model (runs only when `TRAILMATE_API_URL` is set) |

```
pip install -r backend/requirements.txt pytest httpx pytest-playwright
playwright install chromium
pytest
```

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

1. **Backend on Render:** New → Blueprint → this repo (uses `render.yaml`), then add `GROQ_API_KEY` and `OPS_KEY` (any long password for the ops desk) in Environment.
2. **Website on GitHub Pages:** Settings → Pages → Deploy from branch → `main`, folder `/docs`.
3. If Render gives a different address than `https://trailmate-api-rxr4.onrender.com`, put it in `docs/config.js`.

## Limits and next steps

- The catalogue is a **sample** of 32 real Indian adventures with indicative prices, not live inventory.
- Leads and accounts are stored in SQLite on the free server, which can be wiped when it restarts or redeploys. Next: a managed Postgres database.
- Payment is taken by the team on the confirmation call. Next: an online advance payment (e.g. Razorpay) to confirm instantly.
- The free server sleeps after 15 idle minutes, so the first reply can take up to a minute.
- Groq's free plan allows 8,000 tokens a minute per model. The agent keeps each request small (short catalogue in the prompt, trimmed tool results), waits out short limits, falls back to `gpt-oss-120b`, and otherwise tells the visitor how many seconds to wait.
- Calls only go to customers who ticked the consent box, and anyone can turn it off or delete all their data from their account. A real launch would also check numbers against India's Do Not Disturb (NCPR) registry and add OTP verification of the phone number.
- Voice works in Chrome and Edge. Next: real phone calls with Twilio and WhatsApp sending via the WhatsApp Business API.

## Project layout

```
backend/main.py      FastAPI: /api/chat, /api/activities, /api/ops, /api/health, /api/auth/*, /api/me, /api/callbacks
backend/accounts.py  sign-up/log-in, consent, delete-my-data, per-customer activity, call-back list
backend/agent.py     the tool-calling loop and the system prompt
backend/tools.py     search, quote, lead saving, scoring, follow-ups, ops report
backend/data/        activities.json (sample catalogue)
docs/                the website: index.html, ops.html, styles.css, app.js, photos.js (Unsplash photo credits)
tests/               unit, integration and end-to-end tests (see Tests)
```

Built by **Eshan Vijayvargiya**, PGDM (Data Science & Analytics), Narayana Business School:
[LinkedIn](https://www.linkedin.com/in/eshan-vijayvargiya-724584404/) · [GitHub](https://github.com/Eshan-vijayvargiya).
Not affiliated with any travel company.
