"""TrailMate API (FastAPI). Run: uvicorn main:app --reload  (from the backend folder)

GET  /api/health      is the AI switched on?
GET  /api/activities  the catalogue (website cards)
POST /api/chat        one turn with the agent
GET  /api/ops         leads, follow-ups and the daily report (phones masked)
POST /api/auth/signup, /api/auth/login, /api/auth/logout    customer accounts
GET  /api/me, POST /api/me/consent, DELETE /api/me           own profile, call consent, delete my data
GET  /api/callbacks   consenting customers who haven't booked (full numbers only with the X-Ops-Key header)
"""
import hmac
import os
import time
import uuid
from collections import OrderedDict
from contextlib import asynccontextmanager

from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

import accounts
import agent
import tools

API_KEY = os.environ.get("GROQ_API_KEY", "")
OPS_KEY = os.environ.get("OPS_KEY", "")
@asynccontextmanager
async def lifespan(app):
    tools.seed_demo_leads()          # clearly-fake demo data so the ops desk isn't empty on a fresh server
    accounts.seed_demo_users()
    yield


app = FastAPI(title="TrailMate AI", lifespan=lifespan)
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


@app.get("/api/callbacks")
def callbacks(x_ops_key: str | None = Header(None)):
    unlocked = bool(OPS_KEY) and hmac.compare_digest((x_ops_key or "").encode(), OPS_KEY.encode())
    if x_ops_key and not unlocked:
        raise HTTPException(403, "Wrong ops key.")
    return {"unlocked": unlocked, **accounts.callback_list(reveal=unlocked)}


@app.get("/api/health")
def health():
    return {"ok": True, "ai": bool(API_KEY), "model": agent.MODEL, "activities": len(tools.ACTIVITIES)}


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
    except agent.Busy as e:  # every model at its free-plan limit: say how long to wait
        raise HTTPException(503, str(e))
    except Exception:        # network or model error: tell the visitor plainly, no internal details
        raise HTTPException(502, "The AI service didn't answer. Please try again in a moment.")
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
