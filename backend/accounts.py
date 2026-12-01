"""Customer accounts: sign up, log in, what each signed-in customer looked at,
and the call-back list of customers who agreed to be called but haven't booked yet.

Passwords are stored only as salted PBKDF2 hashes. Login tokens are random and stored hashed.
A customer is on the call-back list only if they ticked the call consent box, and they can
turn that off or delete all their data at any time.
"""
import hashlib
import hmac
import re
import secrets
import time
from collections import defaultdict
from datetime import datetime

import tools

PW_ROUNDS = 200_000
TOKEN_DAYS = 30
FAILS: dict = {}            # phone -> recent failed login times


class AuthError(ValueError):
    pass


def _now():
    return tools.now_ist().strftime("%Y-%m-%d %H:%M")


def _db():
    con = tools._db()
    con.executescript("""
    CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT, name TEXT,
        phone TEXT UNIQUE, email TEXT, pw_hash TEXT, salt TEXT, consent_call INTEGER, consent_at TEXT, last_seen TEXT);
    CREATE TABLE IF NOT EXISTS tokens (token TEXT PRIMARY KEY, user_id INTEGER, created_at REAL);
    CREATE TABLE IF NOT EXISTS activity (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, at TEXT,
        kind TEXT, activity_id TEXT, detail TEXT, total INTEGER);""")
    return con


def _hash(password, salt):
    return hashlib.pbkdf2_hmac("sha256", str(password).encode(), bytes.fromhex(salt), PW_ROUNDS).hex()


def _token_hash(token):
    return hashlib.sha256(str(token).encode()).hexdigest()


def _issue(con, user_id):
    token = secrets.token_urlsafe(32)
    con.execute("INSERT INTO tokens VALUES (?,?,?)", (_token_hash(token), user_id, time.time()))
    return token


def public(u):
    return {"name": u["name"], "phone": u["phone"], "email": u["email"] or "",
            "consent_call": bool(u["consent_call"]), "since": u["created_at"]}


def signup(name, phone, password, email="", consent_call=False):
    name = re.sub(r"\s+", " ", str(name or "")).strip()[:60]
    p = tools.clean_phone(phone)
    email = str(email or "").strip()[:120]
    if len(name) < 2:
        raise AuthError("Enter your name.")
    if not p:
        raise AuthError("Enter a valid 10-digit Indian mobile number.")
    if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise AuthError("That email address doesn't look right.")
    if len(str(password or "")) < 6:
        raise AuthError("Use a password with at least 6 characters.")
    salt = secrets.token_hex(16)
    with _db() as con:
        if con.execute("SELECT 1 FROM users WHERE phone=?", (p,)).fetchone():
            raise AuthError("This number already has an account. Log in instead.")
        cur = con.execute(
            "INSERT INTO users (created_at,name,phone,email,pw_hash,salt,consent_call,consent_at,last_seen) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (_now(), name, p, email, _hash(password, salt), salt, int(bool(consent_call)),
             _now() if consent_call else None, _now()))
        token = _issue(con, cur.lastrowid)
        u = con.execute("SELECT * FROM users WHERE id=?", (cur.lastrowid,)).fetchone()
    return {"token": token, "user": public(u)}


def login(phone, password):
    p = tools.clean_phone(phone) or "?"
    t = time.time()
    FAILS[p] = [x for x in FAILS.get(p, []) if t - x < 600]
    if len(FAILS[p]) >= 5:
        raise AuthError("Too many wrong tries. Wait 10 minutes and try again.")
    with _db() as con:
        u = con.execute("SELECT * FROM users WHERE phone=?", (p,)).fetchone()
        if not u or not hmac.compare_digest(_hash(password or "", u["salt"]), u["pw_hash"]):
            FAILS[p].append(t)
            raise AuthError("Wrong mobile number or password.")
        con.execute("UPDATE users SET last_seen=? WHERE id=?", (_now(), u["id"]))
        token = _issue(con, u["id"])
    FAILS.pop(p, None)
    return {"token": token, "user": public(u)}


def user_from_token(token):
    if not token:
        return None
    with _db() as con:
        row = con.execute("SELECT u.*, t.created_at AS token_at FROM tokens t JOIN users u ON u.id=t.user_id "
                          "WHERE t.token=?", (_token_hash(token),)).fetchone()
        if not row or time.time() - row["token_at"] > TOKEN_DAYS * 86400:
            return None
        con.execute("UPDATE users SET last_seen=? WHERE id=?", (_now(), row["id"]))
    return dict(row)


def logout(token):
    with _db() as con:
        con.execute("DELETE FROM tokens WHERE token=?", (_token_hash(token),))


def set_consent(user, consent):
    with _db() as con:
        con.execute("UPDATE users SET consent_call=?, consent_at=? WHERE id=?",
                    (int(bool(consent)), _now() if consent else None, user["id"]))
        return public(con.execute("SELECT * FROM users WHERE id=?", (user["id"],)).fetchone())


def delete_account(user):
    """Removes the account, its login tokens, its activity and any booking leads under that phone."""
    with _db() as con:
        for sql in ("DELETE FROM activity WHERE user_id=?", "DELETE FROM tokens WHERE user_id=?",
                    "DELETE FROM users WHERE id=?"):
            con.execute(sql, (user["id"],))
        con.execute("DELETE FROM leads WHERE phone=?", (user["phone"],))


def describe_search(a):
    """Turns search arguments into words a caller can say: 'Scuba under Rs 5,000 in March'."""
    parts = [str(a[k]) for k in ("query", "category", "difficulty") if a.get(k)]
    for key, fmt in (("near", "near {}"), ("state", "in {}"), ("month", "in {}"), ("age", "for age {}")):
        if a.get(key):
            parts.append(fmt.format(a[key]))
    try:
        if a.get("max_price"):
            parts.append(f"under Rs {int(float(a['max_price'])):,}")
    except (TypeError, ValueError):
        pass
    return " ".join(parts) or "the catalogue"


def log_tool(user_id, name, args, result):
    """Called by the agent after every tool call, so the team knows what a signed-in customer looked at."""
    row = None
    if name == "search_activities" and isinstance(result, list):
        row = ("search", result[0]["id"] if result else None, describe_search(args)[:140], None)
    elif name == "make_quote" and isinstance(result, dict) and "total" in result:
        when = f" on {args['travel_date']}" if tools.parse_date(args.get("travel_date")) else ""
        n = result["people"]
        row = ("quote", result["activity_id"], f"{n} {'person' if n == 1 else 'people'}{when}", result["total"])
    elif name == "create_lead" and isinstance(result, dict) and "lead_id" in result:
        row = ("lead", str(args.get("activity_id", "")).upper(), f"lead #{result['lead_id']}", result["total"])
    if row:
        with _db() as con:
            con.execute("INSERT INTO activity (user_id,at,kind,activity_id,detail,total) VALUES (?,?,?,?,?,?)",
                        (user_id, _now(), *row))


def callback_list(reveal=False):
    """Consenting customers with no booking, most promising first: quoted, then searched, then signed up only."""
    with _db() as con:
        users = [dict(r) for r in con.execute("SELECT * FROM users ORDER BY last_seen DESC LIMIT 500")]
        booked = {r[0] for r in con.execute("SELECT DISTINCT phone FROM leads WHERE status='confirmed'")}
        held = {}
        for r in con.execute("SELECT * FROM leads WHERE COALESCE(status,'on_hold')='on_hold' ORDER BY id"):
            held[r["phone"]] = dict(r)                  # latest unpaid hold per phone
        acts = defaultdict(list)
        for r in con.execute("SELECT * FROM activity ORDER BY id DESC"):
            acts[r["user_id"]].append(dict(r))
    rows = []
    for u in users:
        if not u["consent_call"] or u["phone"] in booked:
            continue
        a = acts[u["id"]]
        quote = next((x for x in a if x["kind"] == "quote"), None)
        search = next((x for x in a if x["kind"] == "search"), None)
        first = u["name"].split()[0].title()
        hold = held.get(u["phone"])
        if hold:
            level = 0
            interest = (f"Held {hold['activity']} for {hold['people']} on {hold['travel_date'] or 'no date'}, "
                        f"Rs {hold['total']:,}; advance Rs {(hold['advance'] or 0):,} not paid")
            opener = (f"Hi {first}, this is TrailMate. Your slot for {hold['activity']} is on hold. "
                      f"Shall I send the payment link for the Rs {(hold['advance'] or 0):,} advance so it's confirmed?")
        elif quote:
            act = tools.BY_ID.get(quote["activity_id"], {}).get("name", quote["activity_id"])
            level, interest = 1, f"Quoted {act}, {quote['detail']}, Rs {quote['total']:,}"
            opener = (f"Hi {first}, this is TrailMate. You checked {act} for {quote['detail']}. "
                      f"Shall I hold a slot for you? Groups of 6 or more get 10% off.")
        elif search:
            level, interest = 2, f"Searched: {search['detail']}"
            opener = (f"Hi {first}, this is TrailMate. You were looking at {search['detail']}. "
                      f"I can share two options that fit your dates and budget.")
        else:
            level, interest = 3, "Signed up, hasn't asked anything yet"
            opener = f"Hi {first}, thanks for joining TrailMate. What kind of adventure are you planning next?"
        rows.append({"name": u["name"], "phone": u["phone"] if reveal else tools.mask(u["phone"]),
                     "email": (u["email"] or "") if reveal else "", "level": level,
                     "stage": ["Held, not paid", "Quoted, not booked", "Searched only", "Signed up only"][level],
                     "interest": interest, "opener": opener, "last_seen": u["last_seen"],
                     "consent_at": u["consent_at"], "searches": sum(x["kind"] == "search" for x in a)})
    rows.sort(key=lambda r: r["level"])            # stable: keeps most recent first within each level
    stats = {"signed_up": len(users), "consented": sum(1 for u in users if u["consent_call"]),
             "booked": sum(1 for u in users if u["phone"] in booked), "to_call": len(rows)}
    return {"rows": rows, "stats": stats}


def seed_demo_users():
    """Clearly-fake customers so the call-back list is not empty on a fresh server."""
    with _db() as con:
        if con.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
            return
    demo = [("Demo Riya", "9876500044", True), ("Demo Arjun", "9876500055", True),
            ("Demo Neha", "9876500066", True), ("Demo Vikram", "9876500077", False)]
    ids = {}
    for name, phone, consent in demo:
        signup(name, phone, secrets.token_urlsafe(12), "", consent)
        with _db() as con:
            ids[name] = con.execute("SELECT id FROM users WHERE phone=?", (phone,)).fetchone()[0]
    log_tool(ids["Demo Riya"], "make_quote", {"travel_date": ""}, tools.make_quote("SKI-GUL", 2))
    log_tool(ids["Demo Arjun"], "search_activities", {"category": "Scuba", "max_price": 5000},
             tools.search_activities(category="Scuba", max_price=5000))
