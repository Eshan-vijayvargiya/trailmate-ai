"""Integration tests: the real HTTP API (FastAPI) with the database, accounts and agent wired together.
Only the AI model is scripted. Needs the backend packages:  pip install -r backend/requirements.txt pytest httpx"""
import functools
import importlib

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

import agent  # noqa: E402
from conftest import ScriptedLLM, call, in_season  # noqa: E402

REAL_RUN_TURN = agent.run_turn


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setenv("OPS_KEY", "ops-secret")
    import main
    main = importlib.reload(main)                       # pick up the keys above
    llm = ScriptedLLM()
    monkeypatch.setattr(main.agent, "run_turn", functools.partial(REAL_RUN_TURN, llm=llm))
    with TestClient(main.app) as client:                # runs the lifespan: demo leads and customers
        yield client, llm


def signup(client, phone="9876543210", consent=True):
    r = client.post("/api/auth/signup", json={"name": "Asha Rao", "phone": phone, "password": "secret1",
                                               "consent_call": consent})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


def test_health_and_catalogue(api):
    client, _ = api
    assert client.get("/api/health").json()["ai"] is True
    assert len(client.get("/api/activities").json()) == 32


def test_chat_needs_sign_in(api):
    client, _ = api
    assert client.post("/api/chat", json={"message": "hi"}).status_code == 401
    assert client.post("/api/chat", json={"message": "hi"}, headers={"Authorization": "Bearer nope"}).status_code == 401


def test_signup_login_me_and_errors(api):
    client, _ = api
    bad = client.post("/api/auth/signup", json={"name": "A R", "phone": "123", "password": "secret1"})
    assert bad.status_code == 400 and "mobile" in bad.json()["detail"]
    auth = signup(client)
    assert client.get("/api/me", headers=auth).json()["name"] == "Asha Rao"
    assert client.post("/api/auth/login", json={"phone": "9876543210", "password": "wrong1"}).status_code == 401
    assert client.post("/api/auth/login", json={"phone": "9876543210", "password": "secret1"}).status_code == 200
    assert client.post("/api/auth/signup", json={"name": "Asha Rao", "phone": "9876543210",
                                                  "password": "secret1"}).status_code == 400


def test_full_booking_over_http(api):
    client, llm = api
    auth, day = signup(client), in_season("PRG-SAP", 20)
    llm.steps += [
        {"content": "", "tool_calls": [call(1, "search_activities", {"query": "paragliding", "near": "Ahmedabad"})]},
        {"content": "Saputara has tandem paragliding. Which date would you like?"},
        {"content": "", "tool_calls": [call(2, "make_quote", {"activity_id": "PRG-SAP", "people": 2, "travel_date": day})]},
        {"content": "Rs 5,000 for 2. Shall I book it?"},
        {"content": "", "tool_calls": [call(3, "create_lead", {"name": "Asha Rao", "phone": "9876543210",
                                                               "activity_id": "PRG-SAP", "travel_date": day, "people": 2})]},
        {"content": "Request sent. We'll call you to confirm."},
    ]
    r1 = client.post("/api/chat", json={"message": "Paragliding near Ahmedabad"}, headers=auth).json()
    sid = r1["session_id"]
    assert r1["ui"]["pick_date"]["activity_id"] == "PRG-SAP" and "quote" not in r1
    r2 = client.post("/api/chat", json={"message": f"{day}, 2 people", "session_id": sid}, headers=auth).json()
    assert r2["ui"]["confirm"]["total"] == 5000
    r3 = client.post("/api/chat", json={"message": "Yes", "session_id": sid}, headers=auth).json()
    assert r3["lead"]["status"] == "requested" and r3["ui"] == {}
    # the server kept the conversation between turns
    assert any(m.get("content") == "Paragliding near Ahmedabad" for m in llm.seen[-1]["messages"])
    ops = client.get("/api/ops").json()
    assert ops["metrics"]["leads"] == 4 and ops["leads"][0]["phone"] == "98xxxxxx10"    # 3 demo leads + ours


def test_call_back_list_is_masked_unless_the_ops_key_is_right(api):
    client, _ = api
    signup(client, "9000000021")
    masked = client.get("/api/callbacks").json()
    assert masked["unlocked"] is False and all("xxxxxx" in r["phone"] for r in masked["rows"])
    assert client.get("/api/callbacks", headers={"X-Ops-Key": "guess"}).status_code == 403
    full = client.get("/api/callbacks", headers={"X-Ops-Key": "ops-secret"}).json()
    assert full["unlocked"] is True and "9000000021" in [r["phone"] for r in full["rows"]]


def test_consent_logout_and_delete(api):
    client, _ = api
    auth = signup(client)
    assert client.post("/api/me/consent", json={"consent_call": False}, headers=auth).json()["consent_call"] is False
    assert client.delete("/api/me", headers=auth).json() == {"deleted": True}
    assert client.get("/api/me", headers=auth).status_code == 401


def test_rate_limit_per_session(api):
    client, _ = api
    auth = signup(client)
    codes = [client.post("/api/chat", json={"message": "hi", "session_id": "s1"}, headers=auth).status_code
             for _ in range(13)]
    assert codes[:12] == [200] * 12 and codes[12] == 429


def test_model_failure_is_reported_plainly(api, monkeypatch):
    client, _ = api
    auth = signup(client)

    def broken(*a, **k):
        raise RuntimeError("Groq error 500")

    import main
    monkeypatch.setattr(main.agent, "run_turn", broken)
    r = client.post("/api/chat", json={"message": "hi"}, headers=auth)
    assert r.status_code == 502 and "didn't answer" in r.json()["detail"] and "Groq" not in r.json()["detail"]


def test_busy_ai_tells_the_visitor_how_long_to_wait(api, monkeypatch):
    client, _ = api
    auth = signup(client)

    def busy(*a, **k):
        raise agent.Busy(30)

    import main
    monkeypatch.setattr(main.agent, "run_turn", busy)
    r = client.post("/api/chat", json={"message": "hi"}, headers=auth)
    assert r.status_code == 503 and "30 seconds" in r.json()["detail"]


def test_no_groq_key_means_503(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "")
    import main
    main = importlib.reload(main)
    with TestClient(main.app) as client:
        auth = signup(client)
        assert client.post("/api/chat", json={"message": "hi"}, headers=auth).status_code == 503
