"""TrailMate API (FastAPI). Run: uvicorn main:app --reload  (from the backend folder)

GET  /api/health      is the AI switched on?
GET  /api/activities  the catalogue (website cards)
POST /api/chat        one turn with the agent
GET  /api/ops         leads, follow-ups and the daily report (phones masked)
POST /api/auth/signup, /api/auth/login, /api/auth/logout    customer accounts
GET  /api/me, POST /api/me/consent, DELETE /api/me           own profile, call consent, delete my data
GET  /api/callbacks   consenting customers who haven't booked (full numbers only with the X-Ops-Key header)
POST /api/pay/start, /api/pay/confirm                         advance payment that confirms a held slot
"""
import hmac
import os
import time
import uuid
from collections import OrderedDict

from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

import accounts
import agent
import payments
import tools

API_KEY = os.environ.get("GROQ_API_KEY", "")
OPS_KEY = os.environ.get("OPS_KEY", "")
app = FastAPI(title="TrailMate AI")
app.add_middleware(CORSMiddleware, allow_origins=os.environ.get("ALLOWED_ORIGINS", "*").split(","),
                   allow_methods=["GET", "POST", "DELETE"], allow_headers=["*"])
SESSIONS: "OrderedDict[str, list]" = OrderedDict()   # session id -> chat history (kept in memory)
PENDING: dict = {}                                   # session -> last quote waiting for the customer's yes
LAST_ACT: dict = {}                                  # session -> last activity the chat was about
MAX_SESSIONS = 500
RATE: dict = {}                                      # session id -> recent request times


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=800)
    session_id: str | None = None
    lang: str = "en"


class SignupIn(BaseModel):
    name: str = Field(max_length=60)
    phone: str = Field(max_length=20)
    password: str = Field(max_length=200)
    email: str = Field(default="", max_length=120)
    consent_call: bool = False


class LoginIn(BaseModel):
    phone: str = Field(max_length=20)
    password: str = Field(max_length=200)


class ConsentIn(BaseModel):
    consent_call: bool


class PayIn(BaseModel):
    lead_id: int
    session_id: str | None = None
    razorpay_payment_id: str = ""
    razorpay_order_id: str = ""
    razorpay_signature: str = ""


@app.on_event("startup")
def startup():
    tools.seed_demo_leads()
    accounts.seed_demo_users()


def bearer(authorization):
    return (authorization or "").removeprefix("Bearer ").strip()


def need_user(authorization):
    user = accounts.user_from_token(bearer(authorization))
    if not user:
        raise HTTPException(401, "Sign in to chat with TrailMate.")
    return user


@app.post("/api/auth/signup")
def signup(body: SignupIn):
    try:
        return accounts.signup(body.name, body.phone, body.password, body.email, body.consent_call)
    except accounts.AuthError as e:
        raise HTTPException(400, str(e))


@app.post("/api/auth/login")
def login(body: LoginIn):
    try:
        return accounts.login(body.phone, body.password)
    except accounts.AuthError as e:
        raise HTTPException(401, str(e))


@app.post("/api/auth/logout")
def logout(authorization: str | None = Header(None)):
    accounts.logout(bearer(authorization))
    return {"ok": True}


@app.get("/api/me")
def me(authorization: str | None = Header(None)):
    return accounts.public(need_user(authorization))


@app.post("/api/me/consent")
def consent(body: ConsentIn, authorization: str | None = Header(None)):
    return accounts.set_consent(need_user(authorization), body.consent_call)


@app.delete("/api/me")
def delete_me(authorization: str | None = Header(None)):
    accounts.delete_account(need_user(authorization))
    return {"deleted": True}


@app.post("/api/pay/start")
def pay_start(body: PayIn, authorization: str | None = Header(None)):
    try:
        return payments.start(body.lead_id, need_user(authorization))
    except payments.PayError as e:
        raise HTTPException(400, str(e))


@app.post("/api/pay/confirm")
def pay_confirm(body: PayIn, authorization: str | None = Header(None)):
    user = need_user(authorization)
    try:
        lead = payments.confirm(body.lead_id, user, body.razorpay_payment_id, body.razorpay_order_id,
                                body.razorpay_signature)
    except payments.PayError as e:
        raise HTTPException(400, str(e))
    msg = (f"Payment of Rs {lead['advance']:,} received. Booking #{lead['id']} is confirmed: {lead['activity']}"
           f" on {lead['travel_date']} for {lead['people']}. The balance is paid at the spot.")
    key = f"{user['id']}:{body.session_id}"
    if body.session_id and key in SESSIONS:           # so the agent knows it's paid if they keep chatting
        SESSIONS[key].append({"role": "assistant", "content": msg})
    return {"status": lead["status"], "lead_id": lead["id"], "paid": lead["advance"], "message": msg,
            "demo": not payments.live()}


@app.get("/api/callbacks")
def callbacks(x_ops_key: str | None = Header(None)):
    unlocked = bool(OPS_KEY) and hmac.compare_digest((x_ops_key or "").encode(), OPS_KEY.encode())
    if x_ops_key and not unlocked:
        raise HTTPException(403, "Wrong ops key.")
    return {"unlocked": unlocked, **accounts.callback_list(reveal=unlocked)}


@app.get("/api/health")
def health():
    return {"ok": True, "ai": bool(API_KEY), "model": agent.MODEL, "activities": len(tools.ACTIVITIES),
            "payments": "razorpay-test" if payments.live() else "demo"}


@app.get("/api/activities")
def activities(category: str = "", q: str = ""):
    if not (category or q):
        return [tools.card(a) for a in tools.ACTIVITIES]
    return tools.search_activities(query=q, category=category, limit=8)


@app.post("/api/chat")
def chat(body: ChatIn, authorization: str | None = Header(None)):
    user = need_user(authorization)
    if not API_KEY:
        raise HTTPException(503, "The owner hasn't added a GROQ_API_KEY yet.")
    sid = body.session_id or uuid.uuid4().hex
    key = f"{user['id']}:{sid}"                       # a session belongs to one account
    now = time.time()
    RATE[sid] = [t for t in RATE.get(sid, []) if now - t < 60] + [now]
    if len(RATE[sid]) > 12:
        raise HTTPException(429, "Too many messages. Wait a minute and try again.")
    history = SESSIONS.pop(key, [])
    try:
        out = agent.run_turn(history, body.message.strip(), API_KEY, body.lang, user=user,
                             on_tool=lambda n, a, r: accounts.log_tool(user["id"], n, a, r))
    except Exception as e:   # network or model error: tell the visitor plainly
        raise HTTPException(502, f"The AI service didn't answer ({str(e)[:120]}). Try again.")
    if out.get("quote"):
        PENDING[key] = out["quote"]
    if out.get("lead"):
        PENDING.pop(key, None)
    if out["cards"] or out.get("quote"):
        LAST_ACT[key] = (out.get("quote") or {}).get("activity_id") or out["cards"][0]["id"]
    out["ui"] = agent.ui_hints(out["reply"], PENDING.get(key), out["cards"], out["lead"], LAST_ACT.get(key))
    out.pop("quote", None)
    history += [{"role": "user", "content": body.message}, {"role": "assistant", "content": out["reply"]}]
    SESSIONS[key] = history[-agent.HISTORY:]
    while len(SESSIONS) > MAX_SESSIONS:
        old = SESSIONS.popitem(last=False)[0]
        PENDING.pop(old, None), LAST_ACT.pop(old, None)
    return {"session_id": sid, **out}


@app.get("/api/ops")
def ops():
    return tools.ops_summary()


@app.get("/")
def root():
    return {"name": "TrailMate AI", "docs": "/docs", "health": "/api/health"}
