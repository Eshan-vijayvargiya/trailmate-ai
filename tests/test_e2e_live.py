"""End-to-end smoke test against the DEPLOYED API with the real AI model. Skipped unless you set the URL:
    set TRAILMATE_API_URL=https://trailmate-api-rxr4.onrender.com      (Windows)
    py -m pytest tests/test_e2e_live.py -v
It creates a throwaway account and deletes it at the end. Uses a few Groq requests."""
import os
import random

import pytest

requests = pytest.importorskip("requests")
BASE = os.environ.get("TRAILMATE_API_URL", "").rstrip("/")
pytestmark = pytest.mark.skipif(not BASE, reason="set TRAILMATE_API_URL to run the live test")


@pytest.fixture(scope="module")
def account():
    phone = "90000" + "".join(random.choice("0123456789") for _ in range(5))
    r = requests.post(f"{BASE}/api/auth/signup", timeout=90, json={
        "name": "E2E Test", "phone": phone, "password": "e2e-" + phone, "consent_call": True})
    assert r.status_code == 200, r.text
    auth = {"Authorization": "Bearer " + r.json()["token"]}
    yield {"phone": phone, "auth": auth}
    requests.delete(f"{BASE}/api/me", headers=auth, timeout=30)            # leave no test data behind


def chat(account, message, session=None, lang="en"):
    r = requests.post(f"{BASE}/api/chat", headers=account["auth"], timeout=90,
                      json={"message": message, "session_id": session, "lang": lang})
    assert r.status_code == 200, r.text
    return r.json()


def test_server_is_up_with_ai():
    h = requests.get(f"{BASE}/api/health", timeout=90).json()
    assert h["ok"] and h["ai"] and h["activities"] == 32


def test_agent_searches_and_answers(account):
    out = chat(account, "Paragliding near Ahmedabad for 2 people")
    assert out["reply"] and any(s["tool"] == "search_activities" for s in out["steps"])
    assert "PRG-" not in out["reply"]                                          # no internal ids shown


def test_a_past_date_is_never_booked(account):
    out = chat(account, "Book rafting in Rishikesh for 2 on 2020-03-15, my details are on my account")
    assert out["lead"] is None


def test_hindi_mode_answers_in_hindi(account):
    out = chat(account, "Scuba under 5000", lang="hi")
    assert any("ऀ" <= ch <= "ॿ" for ch in out["reply"])              # Devanagari letters


def test_signed_up_customer_is_on_the_call_back_list(account):
    rows = requests.get(f"{BASE}/api/callbacks", timeout=30).json()["rows"]
    masked = account["phone"][:2] + "xxxxxx" + account["phone"][-2:]
    assert masked in [r["phone"] for r in rows]
