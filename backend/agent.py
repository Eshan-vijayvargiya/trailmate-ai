"""TrailMate's brain: a tool-calling loop on Groq.

1. Send the conversation + the 3 tool descriptions to the model.
2. If it asks for a tool, run the Python function and send back the result.
3. Repeat (max 5 rounds) until it writes a normal reply.
Every tool call is recorded, so the website can show the agent's steps live.
"""
import json
import math
import re
import unicodedata
import os
import time
from datetime import date

import requests

import tools

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
MODEL = os.environ.get("GROQ_MODEL", "openai/gpt-oss-20b")
# Free Groq plan: 8,000 tokens a minute *per model*, so a second model doubles the room before visitors wait.
MODELS = list(dict.fromkeys(m.strip() for m in os.environ.get("GROQ_MODELS", f"{MODEL},openai/gpt-oss-120b").split(",") if m.strip()))
RETRY_WAIT_MAX = 8          # seconds worth waiting for before trying the backup model
MAX_ROUNDS = 5
HISTORY = 12

GROUPS = {}
for _a in tools.ACTIVITIES:
    GROUPS.setdefault(_a["category"], []).append(f"{_a['id']} {_a['place'].split(',')[0]}")
INDEX = "\n".join(f"{cat}: " + "; ".join(items) for cat, items in GROUPS.items())   # short: ~210 tokens

SYSTEM = f"""You are TrailMate, a friendly booking agent for an Indian adventure-travel company.
Today is {{today}}. Language: reply {{lang_hint}}

How you work:
- Recommend only activities from the catalogue below. Use search_activities to filter (price, month, age, city).
- Never state a price yourself: call make_quote and use its numbers. Prices are indicative samples.
- To book you need the activity, a travel date and the number of people. Dates must be after today; if the
  customer gives a day and month without a year, use the next time that date comes. To get a date, ask
  "Which date would you like?" (the website shows a calendar).
- Check season_status and in_season in the quote. Never say an activity is available now when its season is
  closed; offer its next season instead. Never book a date outside the season.
- Read the quote back once (activity, date, people, total) and ask them to confirm; the website shows a
  Confirm button. When they confirm, call create_lead straight away. Don't ask them to confirm twice.
- create_lead sends a booking REQUEST. Never say the booking is confirmed: say the request is received and
  the team will call them to confirm it and share payment details.
- Keep replies short and easy to speak aloud: at most 70 words, no tables, no markdown symbols.
- Never say "let me check" or "let me fetch": call the tool now, in this same turn, and give the answer.
  When the customer names an activity, people and a date, search AND quote before you reply.
- If something isn't in the catalogue, say so and suggest the closest option.
- Never show activity ids (like PRG-SAP) to the customer; use the activity and place names.

Catalogue by type (id and place; use search_activities for details, make_quote for prices):
{INDEX}"""

LABELS = {"search_activities": "Searched the catalogue", "make_quote": "Built a quote",
          "create_lead": "Sent the booking request"}


class Busy(RuntimeError):
    """Every model is at its rate limit. The message is safe to show visitors."""

    def __init__(self, wait):
        self.wait = wait
        super().__init__(f"TrailMate is busy right now. Please try again in about {wait} seconds.")


def _seconds(value):
    """Groq wait headers: '2', '7.66s', '1m3.5s', '250ms' -> seconds."""
    v = str(value or "").strip()
    if re.fullmatch(r"\d+(\.\d+)?", v):
        return float(v)
    parts = re.findall(r"(\d+(?:\.\d+)?)(ms|h|m|s)", v)
    return sum(float(n) * {"ms": 0.001, "s": 1, "m": 60, "h": 3600}[u] for n, u in parts) or None


def _wait_from(r):
    for h in ("retry-after", "x-ratelimit-reset-tokens", "x-ratelimit-reset-requests"):
        w = _seconds(r.headers.get(h))
        if w:
            return w
    return 20.0


def groq_chat(messages, api_key, use_tools=True):
    """One model call. On a rate limit: wait if it's short, else try the backup model, else raise Busy."""
    soonest = None
    for model in MODELS:
        for attempt in range(2):
            body = {"model": model, "messages": messages, "temperature": 0.3}
            if use_tools:
                body["tools"], body["tool_choice"] = tools.TOOLS_SPEC, "auto"
            if model.startswith("openai/gpt-oss"):
                body["reasoning_effort"] = "low"
            r = requests.post(GROQ_URL, headers={"Authorization": f"Bearer {api_key}"}, json=body, timeout=45)
            if r.status_code == 429:
                wait = _wait_from(r)
                if attempt == 0 and wait <= RETRY_WAIT_MAX:
                    time.sleep(wait)
                    continue
                soonest = wait if soonest is None else min(soonest, wait)
                break
            if r.status_code != 200:
                raise RuntimeError(f"Groq error {r.status_code}")     # the body can hold account details
            return r.json()["choices"][0]["message"]
    raise Busy(max(5, math.ceil(soonest or 20)))


def plain_text(text):
    """The chat shows plain text and can read it aloud, so drop markdown the model sometimes adds."""
    text = re.sub(r"(\*\*|__)(.+?)\1", r"\2", text or "")             # **bold** / __bold__
    text = re.sub(r"(?m)^\s*[*-]\s+", "• ", text)                     # * item / - item -> • item
    text = re.sub(r"(?m)^#+\s*", "", text).replace("*", "")           # headings, stray stars
    return re.sub(r"\n{3,}", "\n\n", text).strip()


COMPACT = ("id", "name", "place", "price", "season", "duration", "min_age")


def for_model(name, result):
    """What the model needs from a tool result, nothing more (tokens are the free plan's limit)."""
    if name == "search_activities" and isinstance(result, list):
        return [{k: r[k] for k in COMPACT if k in r} for r in result]
    return result


def describe(name, args, result):
    """One readable line per tool call for the 'agent steps' panel."""
    if name == "search_activities":
        filters = ", ".join(f"{k}={v}" for k, v in args.items() if v not in ("", None) and k != "limit")
        return f"{len(result)} match(es)" + (f" for {filters}" if filters else "")
    if isinstance(result, dict) and result.get("error"):
        return result["error"]
    if name == "make_quote":
        return f"{result['activity']} x {result['people']} = Rs {result['total']:,}"
    if name == "create_lead":
        return f"Request #{result['lead_id']} saved, {result['temperature']} lead ({result['reason']})"
    return ""


def run_turn(history, message, api_key, lang="en", llm=groq_chat, user=None, on_tool=None):
    """history: list of {'role','content'} from earlier turns (kept by the server per session).
    Returns reply text, the steps taken, activity cards to show, and any lead created."""
    lang_hint = ("ONLY in simple Hindi in Devanagari script, because the customer switched the site to Hindi, even "
                 "if they type in English. Write rupee amounts and dates with digits.") if lang == "hi" \
        else "in the language the customer writes in (English, Hindi or Hinglish)."
    system = SYSTEM.format(today=tools.today_ist().isoformat(), lang_hint=lang_hint)
    if user:   # signed-in customer: never ask again for what we already have
        system += (f"\nThe customer is signed in as {user['name']}, mobile {user['phone']}. Don't ask for their name "
                   f"or phone; use these in create_lead, still only after they confirm the booking.")
    messages = [{"role": "system", "content": system}]
    messages += history[-HISTORY:] + [{"role": "user", "content": message}]
    steps, cards, lead, quote = [], {}, None, None
    for _ in range(MAX_ROUNDS):
        msg = llm(messages, api_key, True)
        calls = msg.get("tool_calls") or []
        if not calls:
            reply = (msg.get("content") or "").strip()
            break
        messages.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": calls})
        for c in calls:
            name = c["function"]["name"]
            try:
                args = json.loads(c["function"].get("arguments") or "{}")
                result = tools.RUN[name](**args) if name in tools.RUN else {"error": f"Unknown tool {name}"}
            except (TypeError, ValueError, json.JSONDecodeError) as e:
                args, result = {}, {"error": f"Bad arguments: {e}"}
            steps.append({"tool": name, "label": LABELS.get(name, name), "detail": describe(name, args, result)})
            if on_tool:
                try:
                    on_tool(name, args, result)
                except Exception:   # logging must never break the conversation
                    pass
            if name == "search_activities" and isinstance(result, list):
                for r in result:
                    cards[r["id"]] = r
            if name == "make_quote" and "activity_id" in result:
                quote = result
                cards.setdefault(result["activity_id"], tools.card(tools.BY_ID[result["activity_id"]]))
            if name == "create_lead" and "lead_id" in result:
                lead = result
            messages.append({"role": "tool", "tool_call_id": c.get("id", name), "name": name,
                             "content": json.dumps(for_model(name, result), ensure_ascii=False)[:4000]})
    else:
        reply = llm(messages + [{"role": "user", "content": "Reply to the customer now in one short message."}],
                    api_key, False).get("content", "").strip()
    reply = plain_text(reply)
    return {"reply": reply or "Sorry, I lost my trail there. Could you say that again?",
            "steps": steps, "cards": list(cards.values())[:4], "lead": lead, "quote": quote}


ASKS_DATE = re.compile(r"\b(date|dates|when|which day|what day)\b|तार[ीि]ख|दिनांक|तिथि|कब|किस दिन", re.I)
ASKS_CONFIRM = re.compile(r"confirm|book|proceed|hold|go ahead|shall i|should i|would you like|पुष्टि|बुक", re.I)


def ui_hints(reply, pending, cards, lead, last_activity=None):
    """Buttons the website should show under this reply: a calendar when the agent asks for a date,
    Confirm / Change date when a bookable quote is waiting for a yes."""
    ui = {}
    if lead:
        return ui
    ref = (pending or {}).get("activity_id") or (cards[0]["id"] if cards else None) or last_activity
    a = tools.BY_ID.get(ref or "")
    text = unicodedata.normalize("NFD", reply)          # so Hindi letters with a dot (ख़) still match
    if ("?" in reply or "।" in reply) and ASKS_DATE.search(text):
        ui["pick_date"] = ({"activity_id": a["id"], "activity": a["name"], "months": a["months"],
                            "season": tools.card(a)["season"]} if a else
                           {"activity_id": "", "activity": "your trip", "months": list(range(1, 13)), "season": "all year"})
        ui["pick_date"]["today"] = tools.today_ist().isoformat()
    if pending and pending.get("bookable") and ASKS_CONFIRM.search(reply):
        ui["confirm"] = {"activity_id": pending["activity_id"], "activity": pending["activity"],
                         "people": pending["people"], "travel_date": pending["travel_date"],
                         "total": pending["total"], "months": tools.BY_ID[pending["activity_id"]]["months"]}
    return ui
