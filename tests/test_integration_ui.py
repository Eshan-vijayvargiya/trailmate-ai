"""Integration tests for the website: the real pages in a real browser (Playwright + Chromium), with the
API answered by stand-in responses. Checks the sign-in gate, calendar, confirm button, Hindi mode and ops desk.
Needs:  pip install pytest-playwright  and  playwright install chromium"""
import functools
import http.server
import json
import threading
from pathlib import Path

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

DOCS = Path(__file__).resolve().parents[1] / "docs"
ACTIVITIES = json.loads((DOCS / "activities.json").read_text(encoding="utf-8"))
USER = {"name": "Asha Rao", "phone": "9876543210", "email": "", "consent_call": True, "since": "2026-12-01 10:00"}
BIR = {"activity_id": "PRG-BIR", "activity": "Tandem paragliding", "months": [3, 4, 5, 10, 11], "season": "Mar-May, Oct-Nov"}


@pytest.fixture(scope="module")
def site():
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(DOCS))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as e:                     # browser not installed on this machine
            pytest.skip(f"Chromium not available: {e}")
        yield b
        b.close()


class FakeAPI:
    """Answers the website's API calls and records what it sent."""

    def __init__(self, chat_replies=()):
        self.replies, self.sent = list(chat_replies), []

    def __call__(self, route):
        req, url = route.request, route.request.url
        body = json.loads(req.post_data) if req.post_data else None
        if "/api/" not in url:
            return route.continue_() if url.startswith("http://127.0.0.1") else route.abort()
        self.sent.append({"url": url, "body": body, "headers": req.headers})
        if "/api/health" in url:
            return route.fulfill(json={"ai": True})
        if "/api/activities" in url:
            return route.fulfill(json=ACTIVITIES)
        if "/api/auth/signup" in url:
            return route.fulfill(json={"token": "T1", "user": USER})
        if "/api/me" in url:
            return route.fulfill(json=USER)
        if "/api/chat" in url:
            reply = self.replies.pop(0) if self.replies else {"reply": "OK."}
            return route.fulfill(json={"session_id": "s1", "steps": [], "cards": [], "lead": None, "ui": {}, **reply})
        if "/api/ops" in url:
            return route.fulfill(json={"metrics": {"leads": 0, "hot": 0, "warm": 0, "cold": 0, "pipeline": 0},
                                       "leads": [], "followups": [], "report": "No leads yet."})
        if "/api/callbacks" in url:
            unlocked = req.headers.get("x-ops-key") == "ops-secret"
            if req.headers.get("x-ops-key") and not unlocked:
                return route.fulfill(status=403, json={"detail": "Wrong ops key."})
            return route.fulfill(json={"unlocked": unlocked, "stats": {"signed_up": 1, "consented": 1, "booked": 0, "to_call": 1},
                                       "rows": [{"name": "Kiran Q", "phone": "9000000001" if unlocked else "90xxxxxx01",
                                                 "email": "", "level": 1, "stage": "Quoted, not booked",
                                                 "interest": "Quoted Tandem paragliding", "opener": "Hi Kiran",
                                                 "last_seen": "2026-12-01 10:00", "consent_at": "2026-12-01 10:00"}]})
        return route.fulfill(status=404, json={})

    def chats(self):
        return [s for s in self.sent if "/api/chat" in s["url"]]


def open_page(browser, site, api, signed_in, page_name="index.html"):
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.route("**/*", api)
    if signed_in:
        page.add_init_script("localStorage.setItem('tm_token', 'T1')")
    page.goto(f"{site}/{page_name}?api={site}")
    page.wait_for_function("document.getElementById('status').textContent.includes('online') || location.pathname.endsWith('ops.html')")
    return page


def test_first_message_asks_to_sign_in_then_sends_it(browser, site):
    api = FakeAPI([{"reply": "Here you go."}])
    page = open_page(browser, site, api, signed_in=False)
    page.fill("#q", "Rafting near Delhi")
    page.click(".send")
    assert page.locator("#auth").is_visible() and not api.chats()
    page.fill("#auth input[name=name]", "Asha Rao")
    page.fill("#auth input[name=phone]", "9876543210")
    page.fill("#auth input[name=password]", "secret1")
    page.check("#auth input[name=consent_call]")
    page.click("#auth [type=submit]")
    page.wait_for_selector("#log .msg.bot >> text=Here you go.")
    signup = next(s for s in api.sent if "/api/auth/signup" in s["url"])
    assert signup["body"]["consent_call"] is True and signup["body"]["phone"] == "9876543210"
    chat = api.chats()[0]
    assert chat["body"]["message"] == "Rafting near Delhi" and chat["headers"]["authorization"] == "Bearer T1"
    assert page.text_content("#account").strip() == "Hi, Asha"
    page.close()


def test_calendar_blocks_past_and_off_season_days_and_sends_the_pick(browser, site):
    api = FakeAPI([{"reply": "Which date would you like?", "ui": {"pick_date": {**BIR, "today": "2026-12-01"}}},
                   {"reply": "Shall I book it?", "ui": {"confirm": {**BIR, "people": 2, "travel_date": "2027-03-15", "total": 6000}}},
                   {"reply": "Request sent.", "lead": {"lead_id": 9, "activity": "Tandem paragliding", "travel_date": "2027-03-15",
                                                      "total": 6000, "status": "requested",
                                                      "followups": [{"task": "Call back", "due": "2026-12-02 12:00"}]}}])
    page = open_page(browser, site, api, signed_in=True)
    page.fill("#q", "Paragliding in Bir for 2")
    page.click(".send")
    page.wait_for_selector(".cal")
    assert page.text_content(".cal-head strong") == "Mar 2027"                 # first month in season
    page.click('.cal-head .nav[data-step="-1"]')                                # back to Feb: off season
    assert page.locator(".cal-grid button:not([disabled])").count() == 0
    page.click('.cal-head .nav[data-step="1"]')
    page.click('.cal-grid button[data-d="2027-03-15"]')
    page.wait_for_selector(".actions")
    assert "(2027-03-15)" in api.chats()[1]["body"]["message"]
    page.click('.actions [data-act="yes"]')
    page.wait_for_selector(".leadcard")
    assert "Book it." in api.chats()[2]["body"]["message"]
    card = page.text_content(".leadcard")
    assert "Booking request #9 sent" in card and "confirm" in card and "Paid" not in card
    page.close()


def test_hindi_mode_changes_buttons_and_is_sent_to_the_agent(browser, site):
    api = FakeAPI([{"reply": "नमस्ते"}])
    page = open_page(browser, site, api, signed_in=True)
    page.click('.lang [data-lang="hi"]')
    assert "पैराग्लाइडिंग" in page.text_content("#chips") and "नमस्ते" in page.text_content("#log")
    page.locator("#chips button").first.click()
    page.wait_for_selector("#log .msg.bot >> text=नमस्ते")
    assert api.chats()[0]["body"]["lang"] == "hi"
    page.close()


def test_ops_desk_unlocks_full_numbers_only_with_the_key(browser, site):
    api = FakeAPI()
    page = open_page(browser, site, api, signed_in=False, page_name="ops.html")
    page.wait_for_selector("#calls >> text=90xxxxxx01")
    assert page.is_disabled("#csv")
    page.fill("#opskey", "ops-secret")
    page.click("#unlock [type=submit]")
    page.wait_for_selector("#calls >> text=9000000001")
    assert page.is_enabled("#csv")
    page.close()
