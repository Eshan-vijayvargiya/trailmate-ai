"""The agent's tools: search the catalogue, quote a price, save a booking lead.

Plain Python, no AI here. The model only decides WHICH tool to call and with what;
these functions do the work, so prices and leads can never be made up by the model.
"""
import json
import re
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

DATA = Path(__file__).parent / "data"
ACTIVITIES = json.loads((DATA / "activities.json").read_text(encoding="utf-8"))
BY_ID = {a["id"]: a for a in ACTIVITIES}
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
GROUP_DISCOUNT_FROM, GROUP_DISCOUNT = 6, 0.10
DB_PATH = DATA / "leads.db"
IST = ZoneInfo("Asia/Kolkata")          # the server runs in UTC; the business runs on India time


def now_ist():
    return datetime.now(IST).replace(tzinfo=None)


def today_ist():
    return now_ist().date()


def month_number(value):
    """'March', 'mar', 3 or '2026-03-14' -> 3. None if unreadable."""
    if value in (None, ""):
        return None
    if isinstance(value, int):
        return value if 1 <= value <= 12 else None
    s = str(value).strip().lower()
    if re.match(r"\d{4}-\d{2}-\d{2}", s):
        return int(s[5:7])
    if s.isdigit():
        return month_number(int(s))
    return next((i + 1 for i, m in enumerate(MONTHS) if s.startswith(m)), None)


def card(a):
    """What the website shows for one activity."""
    return {k: a[k] for k in ("id", "name", "category", "place", "state", "near", "price", "duration",
                              "difficulty", "min_age", "note")} | {
        "season": ", ".join(MONTHS[m - 1].title() for m in sorted(a["months"]))}


# ---------------- tool 1: search ----------------
def search_activities(query="", category="", state="", near="", max_price=None, month=None,
                      age=None, difficulty="", limit=5):
    """Filter the catalogue, then rank by how many query words match."""
    m = month_number(month)
    words = [w for w in re.findall(r"[a-z]+", (query or "").lower()) if len(w) > 2]
    out = []
    for a in ACTIVITIES:
        if category and category.lower() not in a["category"].lower():
            continue
        if state and state.lower() not in a["state"].lower():
            continue
        if near and near.lower() not in (a["near"] + " " + a["place"]).lower():
            continue
        if max_price and a["price"] > float(max_price):
            continue
        if m and m not in a["months"]:
            continue
        if age is not None and str(age).isdigit() and int(age) < a["min_age"]:
            continue
        if difficulty and difficulty.lower() != a["difficulty"].lower():
            continue
        text = " ".join(str(a[k]) for k in ("name", "category", "place", "state", "near", "note")).lower()
        score = sum(w in text for w in words)
        if words and score == 0 and not (category or state or near):
            continue
        out.append((score, -a["price"], a))
    if any(score for score, _, _ in out):          # some activities match the words: drop the ones that don't
        out = [t for t in out if t[0]]
    out.sort(key=lambda t: (-t[0], -t[1]))
    return [card(a) for _, _, a in out[:max(1, min(int(limit or 5), 8))]]


# ---------------- tool 2: quote ----------------
# ---------------- dates and seasons ----------------
def next_open(a, today=None):
    """Today if the activity is in season now, else the 1st of its next season month."""
    today = today or today_ist()
    for k in range(13):
        m, y = (today.month - 1 + k) % 12 + 1, today.year + (today.month - 1 + k) // 12
        if m in a["months"]:
            return today if k == 0 else date(y, m, 1)
    return None


def next_date_in_season(a, min_days=1, today=None):
    """First in-season date at least min_days from today (used for demo data and tests)."""
    return next_open(a, (today or today_ist()) + timedelta(days=min_days))


def season_status(a, today=None):
    today = today or today_ist()
    if today.month in a["months"]:
        return "open now"
    return f"closed now; next season opens {next_open(a, today):%B %Y}"


def past_date_error(d, today):
    try:
        nxt = d.replace(year=today.year)
        if nxt <= today:
            nxt = d.replace(year=today.year + 1)
    except ValueError:                      # 29 Feb
        nxt = date(today.year + 1, 3, 1)
    return (f"{d.isoformat()} is not a future date (today is {today.isoformat()}). "
            f"The next {d:%d %B} is {nxt.isoformat()}. Check the date with the customer.")


def make_quote(activity_id, people=1, travel_date=""):
    a = BY_ID.get(str(activity_id).upper())
    if not a:
        return {"error": f"No activity with id {activity_id}. Search first."}
    today = today_ist()
    d = parse_date(travel_date) if travel_date else None
    if travel_date and not d:
        return {"error": "Give the travel date as YYYY-MM-DD."}
    if d and d <= today:
        return {"error": past_date_error(d, today)}
    people = max(1, int(people or 1))
    subtotal = a["price"] * people
    discount = round(subtotal * GROUP_DISCOUNT) if people >= GROUP_DISCOUNT_FROM else 0
    in_season = None if d is None else d.month in a["months"]
    note = "Indicative sample price, taxes extra."
    if in_season is False:
        note += f" {d:%B} is outside the season ({card(a)['season']}): offer a date in season instead."
    elif d is None:
        note += " Ask for a travel date before booking."
    return {"activity_id": a["id"], "activity": a["name"], "place": a["place"], "people": people,
            "price_per_person": a["price"], "subtotal": subtotal, "group_discount": discount,
            "total": subtotal - discount, "travel_date": d.isoformat() if d else "",
            "in_season": in_season, "bookable": bool(d and in_season),
            "season": card(a)["season"], "season_status": season_status(a, today),
            "advance": advance_for(subtotal - discount), "min_age": a["min_age"], "note": note}


def advance_for(total):
    """20% advance to confirm a slot, rounded to Rs 10, at least Rs 500 (or the full amount if smaller)."""
    return min(total, max(500, round(total * 0.2 / 10) * 10))


# ---------------- tool 3: save lead ----------------
def _db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("""CREATE TABLE IF NOT EXISTS leads (
        id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT, name TEXT, phone TEXT,
        activity_id TEXT, activity TEXT, travel_date TEXT, people INTEGER, total INTEGER,
        temperature TEXT, reason TEXT, followups TEXT, whatsapp TEXT, source TEXT)""")
    have = {r[1] for r in con.execute("PRAGMA table_info(leads)")}
    for col in ("status TEXT", "advance INTEGER", "hold_until TEXT", "paid_at TEXT", "payment_id TEXT", "order_id TEXT"):
        if col.split()[0] not in have:
            con.execute(f"ALTER TABLE leads ADD COLUMN {col}")
    return con


def clean_phone(phone):
    digits = re.sub(r"\D", "", str(phone or ""))
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    return digits if re.fullmatch(r"[6-9]\d{9}", digits) else None


def parse_date(value):
    try:
        return datetime.strptime(str(value)[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def score_lead(travel_date, people, phone_ok, today=None):
    """Hot = ready to book soon; warm = interested; cold = vague. Rules a sales team can read."""
    today = today or today_ist()
    d = parse_date(travel_date)
    days = (d - today).days if d else None
    if phone_ok and days is not None and 0 <= days <= 30:
        return "hot", f"trip in {days} days and phone given"
    if phone_ok and (days is not None or people >= 4):
        return "warm", "phone given, trip not this month" if days is not None else "group enquiry, no date yet"
    return "cold", "no phone or no date"


def followup_plan(temperature, travel_date, now=None):
    now = now or now_ist()
    plan = [("Call back", now + timedelta(hours=2 if temperature == "hot" else 24))]
    d = parse_date(travel_date)
    if d:
        plan.append(("Send packing list and meeting point", datetime.combine(d - timedelta(days=2),
                                                                               datetime.min.time()).replace(hour=10)))
    if temperature != "hot":
        plan.append(("Nudge with a weekend offer", now + timedelta(days=3)))
    return [{"task": t, "due": w.strftime("%Y-%m-%d %H:%M")} for t, w in plan]


def create_lead(name, phone, activity_id, travel_date="", people=1, source="chat", require_date=True):
    """Holds a slot for 24 hours. It is NOT a confirmed booking until the advance is paid."""
    a = BY_ID.get(str(activity_id).upper())
    if not a:
        return {"error": f"No activity with id {activity_id}."}
    if not str(name or "").strip():
        return {"error": "Ask for the customer's name first."}
    p = clean_phone(phone)
    if not p:
        return {"error": "That phone number is not a valid 10-digit Indian mobile. Ask again."}
    today, d = today_ist(), parse_date(travel_date)
    if require_date and not d:
        return {"error": "Ask for the travel date first (YYYY-MM-DD)."}
    if d and d <= today:
        return {"error": past_date_error(d, today)}
    if d and d.month not in a["months"]:
        return {"error": f"{a['name']} doesn't run in {d:%B}. Season: {card(a)['season']}. "
                         f"Offer a date in season; the next one starts {next_open(a, today):%d %B %Y}."}
    people = max(1, int(people or 1))
    q = make_quote(a["id"], people, travel_date)
    temp, reason = score_lead(travel_date, people, True)
    plan = followup_plan(temp, travel_date)
    first = str(name).strip().split()[0].title()
    when = f" on {d:%d %b %Y}" if d else ""
    advance = advance_for(q["total"])
    hold_until = (now_ist() + timedelta(hours=24)).strftime("%Y-%m-%d %H:%M")
    wa = (f"Hi {first}, your slot for {a['name']} at {a['place']}{when} for {people} is on hold till {hold_until}. "
          f"Total Rs {q['total']:,} (taxes extra). Pay Rs {advance:,} advance to confirm. - TrailMate")
    with _db() as con:
        cur = con.execute(
            "INSERT INTO leads (created_at,name,phone,activity_id,activity,travel_date,people,total,"
            "temperature,reason,followups,whatsapp,source,status,advance,hold_until) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (now_ist().strftime("%Y-%m-%d %H:%M"), str(name).strip(), p, a["id"], a["name"],
             d.isoformat() if d else "", people, q["total"], temp, reason, json.dumps(plan), wa, source,
             "on_hold", advance, hold_until))
        lead_id = cur.lastrowid
    return {"lead_id": lead_id, "status": "on_hold", "temperature": temp, "reason": reason, "total": q["total"],
            "advance": advance, "hold_until": hold_until, "travel_date": d.isoformat() if d else "",
            "activity": a["name"], "followups": plan, "whatsapp_draft": wa,
            "say_to_customer": f"The slot is on hold till {hold_until}. It is confirmed only after the "
                               f"Rs {advance:,} advance is paid with the Pay button. Do not call it confirmed."}


def get_lead(lead_id):
    with _db() as con:
        r = con.execute("SELECT * FROM leads WHERE id=?", (lead_id,)).fetchone()
    return dict(r) if r else None


def mark_paid(lead_id, payment_id, order_id=None):
    with _db() as con:
        con.execute("UPDATE leads SET status='confirmed', paid_at=?, payment_id=?, order_id=COALESCE(?, order_id) "
                    "WHERE id=?", (now_ist().strftime("%Y-%m-%d %H:%M"), payment_id, order_id, lead_id))
    return get_lead(lead_id)


# ---------------- ops desk (dashboard + daily report) ----------------
def mask(phone):
    return phone[:2] + "xxxxxx" + phone[-2:] if phone else ""


def ops_summary():
    with _db() as con:
        rows = [dict(r) for r in con.execute("SELECT * FROM leads ORDER BY id DESC LIMIT 200")]
    for r in rows:
        r["phone"] = mask(r["phone"])
        r["followups"] = json.loads(r["followups"] or "[]")
    by = {t: [r for r in rows if r["temperature"] == t] for t in ("hot", "warm", "cold")}
    pipeline = sum(r["total"] or 0 for r in rows if r["temperature"] != "cold")
    paid = [r for r in rows if r.get("status") == "confirmed"]
    collected = sum(r["advance"] or 0 for r in paid)
    top = {}
    for r in rows:
        top[r["activity"]] = top.get(r["activity"], 0) + 1
    top_list = sorted(top.items(), key=lambda kv: -kv[1])[:3]
    due = sorted(({"lead_id": r["id"], "name": r["name"], **f} for r in rows for f in r["followups"]),
                 key=lambda f: f["due"])[:10]
    report = (f"{len(rows)} leads so far: {len(by['hot'])} hot, {len(by['warm'])} warm, {len(by['cold'])} cold. "
              f"{len(paid)} paid, Rs {collected:,} advance collected. "
              f"Pipeline worth Rs {pipeline:,} (hot and warm). "
              + (f"Most asked: {', '.join(f'{n} ({c})' for n, c in top_list)}. " if top_list else "")
              + (f"Call {by['hot'][0]['name']} first." if by["hot"] else "No hot leads yet."))
    return {"metrics": {"leads": len(rows), "hot": len(by["hot"]), "warm": len(by["warm"]),
                        "cold": len(by["cold"]), "pipeline": pipeline, "paid": len(paid), "collected": collected},
            "leads": rows, "followups": due, "report": report}


def seed_demo_leads():
    """A few clearly-fake leads so the ops desk is not empty on a fresh server."""
    with _db() as con:
        if con.execute("SELECT COUNT(*) FROM leads").fetchone()[0]:
            return
    day = lambda aid, n: next_date_in_season(BY_ID[aid], n).isoformat()
    create_lead("Demo Aarav", "9876500011", "RAF-RSK", day("RAF-RSK", 12), 2, "demo")
    create_lead("Demo Meera", "9876500022", "SCB-HAV", day("SCB-HAV", 55), 4, "demo")
    create_lead("Demo Kabir", "9876500033", "PRG-BIR", "", 6, "demo", require_date=False)


TOOLS_SPEC = [
    {"type": "function", "function": {
        "name": "search_activities",
        "description": "Find adventures in the catalogue. Use before recommending anything.",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string", "description": "Free words, e.g. 'rafting', 'snow', 'beach'"},
            "category": {"type": "string"}, "state": {"type": "string"},
            "near": {"type": "string", "description": "Nearest city, e.g. Delhi, Ahmedabad"},
            "max_price": {"type": "number", "description": "Max price per person in rupees"},
            "month": {"type": "string", "description": "Month name or YYYY-MM-DD"},
            "age": {"type": "integer", "description": "Youngest traveller's age"},
            "difficulty": {"type": "string", "enum": ["Easy", "Moderate", "Hard"]},
            "limit": {"type": "integer"}}}}},
    {"type": "function", "function": {
        "name": "make_quote",
        "description": "Price for an activity, people and date. Always use this for any price you state.",
        "parameters": {"type": "object", "required": ["activity_id"], "properties": {
            "activity_id": {"type": "string"}, "people": {"type": "integer"},
            "travel_date": {"type": "string", "description": "YYYY-MM-DD, must be after today"}}}}},
    {"type": "function", "function": {
        "name": "create_lead",
        "description": "Hold a slot for 24 hours after the customer confirmed activity, future in-season date "
                       "and people. Not a confirmed booking: they pay the advance with the Pay button.",
        "parameters": {"type": "object", "required": ["name", "phone", "activity_id"], "properties": {
            "name": {"type": "string"}, "phone": {"type": "string"}, "activity_id": {"type": "string"},
            "travel_date": {"type": "string", "description": "YYYY-MM-DD"}, "people": {"type": "integer"}}}}},
]

RUN = {"search_activities": search_activities, "make_quote": make_quote, "create_lead": create_lead}
