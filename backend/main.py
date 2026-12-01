"""TrailMate API (FastAPI). Run: uvicorn main:app --reload  (from the backend folder)

GET  /api/health      is the AI switched on?
GET  /api/activities  the catalogue (website cards)
POST /api/chat        one turn with the agent
GET  /api/ops         leads, follow-ups and the daily report (phones masked)
"""
import os
import time
import uuid
from collections import OrderedDict

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

import agent
import tools

API_KEY = os.environ.get("GROQ_API_KEY", "")
app = FastAPI(title="TrailMate AI")
app.add_middleware(CORSMiddleware, allow_origins=os.environ.get("ALLOWED_ORIGINS", "*").split(","),
                   allow_methods=["GET", "POST"], allow_headers=["*"])
SESSIONS: "OrderedDict[str, list]" = OrderedDict()   # session id -> chat history (kept in memory)
MAX_SESSIONS = 500
RATE: dict = {}                                      # session id -> recent request times


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=800)
    session_id: str | None = None
    lang: str = "en"


@app.on_event("startup")
def startup():
    tools.seed_demo_leads()


@app.get("/api/health")
def health():
    return {"ok": True, "ai": bool(API_KEY), "model": agent.MODEL, "activities": len(tools.ACTIVITIES)}


@app.get("/api/activities")
def activities(category: str = "", q: str = ""):
    if not (category or q):
        return [tools.card(a) for a in tools.ACTIVITIES]
    return tools.search_activities(query=q, category=category, limit=8)


@app.post("/api/chat")
def chat(body: ChatIn):
    if not API_KEY:
        raise HTTPException(503, "The owner hasn't added a GROQ_API_KEY yet.")
    sid = body.session_id or uuid.uuid4().hex
    now = time.time()
    RATE[sid] = [t for t in RATE.get(sid, []) if now - t < 60] + [now]
    if len(RATE[sid]) > 12:
        raise HTTPException(429, "Too many messages. Wait a minute and try again.")
    history = SESSIONS.pop(sid, [])
    try:
        out = agent.run_turn(history, body.message.strip(), API_KEY, body.lang)
    except Exception as e:   # network or model error: tell the visitor plainly
        raise HTTPException(502, f"The AI service didn't answer ({str(e)[:120]}). Try again.")
    history += [{"role": "user", "content": body.message}, {"role": "assistant", "content": out["reply"]}]
    SESSIONS[sid] = history[-agent.HISTORY:]
    while len(SESSIONS) > MAX_SESSIONS:
        SESSIONS.popitem(last=False)
    return {"session_id": sid, **out}


@app.get("/api/ops")
def ops():
    return tools.ops_summary()


@app.get("/")
def root():
    return {"name": "TrailMate AI", "docs": "/docs", "health": "/api/health"}
