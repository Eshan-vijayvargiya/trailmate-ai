"""Offline tests for customer accounts and the call-back list (no AI, no network)."""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import accounts  # noqa: E402
import agent  # noqa: E402
import tools  # noqa: E402

tools.DB_PATH = Path(tempfile.mkdtemp()) / "test.db"


def test_signup_login_and_bad_password():
    out = accounts.signup("Asha Rao", "+91 98765 43210", "secret1", "asha@example.com", True)
    assert out["user"]["phone"] == "9876543210" and out["token"]
    assert accounts.user_from_token(out["token"])["name"] == "Asha Rao"
    assert accounts.login("9876543210", "secret1")["user"]["name"] == "Asha Rao"
    for bad in [("98765", "secret1"), ("9876543210", "wrong!")]:
        try:
            accounts.login(*bad)
            assert False, "login should fail"
        except accounts.AuthError:
            pass
    try:
        accounts.signup("Asha Again", "9876543210", "secret2")
        assert False, "duplicate phone should fail"
    except accounts.AuthError:
        pass


def test_password_is_not_stored_in_plain_text():
    accounts.signup("Plain Check", "9123456780", "hunter22")
    with accounts._db() as con:
        row = con.execute("SELECT pw_hash, salt FROM users WHERE phone='9123456780'").fetchone()
    assert "hunter22" not in row["pw_hash"] and len(row["salt"]) == 32


def test_callback_list_needs_consent_and_skips_bookings():
    quoted = accounts.signup("Kiran Quote", "9000000001", "pass123", consent_call=True)
    accounts.signup("No Consent", "9000000002", "pass123", consent_call=False)
    booked = accounts.signup("Booked Bina", "9000000003", "pass123", consent_call=True)
    uid = accounts.user_from_token(quoted["token"])["id"]
    agent_tools_args = {"activity_id": "PRG-BIR", "people": 2,
                        "travel_date": tools.next_date_in_season(tools.BY_ID["PRG-BIR"], 40).isoformat()}
    accounts.log_tool(uid, "make_quote", agent_tools_args, tools.make_quote(**agent_tools_args))
    hold = tools.create_lead("Booked Bina", "9000000003", "RAF-RSK", "", 2, require_date=False)
    out = accounts.callback_list()
    names = [r["name"] for r in out["rows"]]
    assert "Kiran Quote" in names and "No Consent" not in names
    assert out["rows"][0]["name"] == "Booked Bina" and out["rows"][0]["stage"] == "Held, not paid"
    tools.mark_paid(hold["lead_id"], "demo_1")                                   # paid -> off the list
    out = accounts.callback_list()
    assert "Booked Bina" not in [r["name"] for r in out["rows"]]
    kiran = next(r for r in out["rows"] if r["name"] == "Kiran Quote")
    assert kiran["level"] == 1 and "xxxxxx" in kiran["phone"] and "Tandem paragliding" in kiran["opener"]
    assert accounts.callback_list(reveal=True)["rows"][0]["phone"].isdigit()
    assert booked["user"]["consent_call"]


def test_consent_off_and_delete_my_data():
    out = accounts.signup("Del Me", "9000000009", "pass123", consent_call=True)
    user = accounts.user_from_token(out["token"])
    assert accounts.set_consent(user, False)["consent_call"] is False
    tools.create_lead("Del Me", "9000000009", "SKI-GUL", "", 1, require_date=False)
    accounts.delete_account(user)
    assert accounts.user_from_token(out["token"]) is None
    with accounts._db() as con:
        assert not con.execute("SELECT 1 FROM leads WHERE phone='9000000009'").fetchone()


def test_agent_reports_tool_calls_and_knows_the_user():
    seen, prompts = [], []

    def fake_llm(messages, key, use_tools):
        prompts.append(messages[0]["content"])
        if len(prompts) == 1:
            return {"tool_calls": [{"id": "1", "function": {"name": "search_activities",
                                                             "arguments": '{"category": "Rafting"}'}}]}
        return {"content": "Found rafting for you."}

    out = agent.run_turn([], "rafting please", "k", llm=fake_llm,
                         user={"name": "Asha Rao", "phone": "9876543210"},
                         on_tool=lambda n, a, r: seen.append(n))
    assert seen == ["search_activities"] and "Asha Rao" in prompts[0] and out["reply"]


def test_demo_payment_confirms_only_your_own_hold():
    import payments
    me = accounts.signup("Pay Er", "9000000010", "pass123")
    other = accounts.signup("Not Me", "9000000011", "pass123")
    d = tools.next_date_in_season(tools.BY_ID["RAF-RSK"], 15).isoformat()
    lead = tools.create_lead("Pay Er", "9000000010", "RAF-RSK", d, 2)
    user = accounts.user_from_token(me["token"])
    start = payments.start(lead["lead_id"], user)
    assert start["mode"] == "demo" and start["amount"] == lead["advance"]
    try:
        payments.start(lead["lead_id"], accounts.user_from_token(other["token"]))
        assert False, "someone else's booking must not be payable"
    except payments.PayError:
        pass
    assert payments.confirm(lead["lead_id"], user)["status"] == "confirmed"


def test_razorpay_signature_check():
    import hashlib, hmac
    import payments
    sig = hmac.new(b"s3cret", b"order_1|pay_1", hashlib.sha256).hexdigest()
    assert payments.signature_ok("order_1", "pay_1", sig, secret="s3cret")
    assert not payments.signature_ok("order_1", "pay_2", sig, secret="s3cret")


def test_ui_hints_calendar_and_confirm():
    q = tools.make_quote("RAF-RSK", 2, tools.next_date_in_season(tools.BY_ID["RAF-RSK"], 10).isoformat())
    ui = agent.ui_hints("Which date would you like?", None, [tools.card(tools.BY_ID["RAF-RSK"])], None)
    assert ui["pick_date"]["activity_id"] == "RAF-RSK" and "confirm" not in ui
    ui = agent.ui_hints("That's Rs 2,400 for 2. Shall I hold it for you?", q, [], None)
    assert ui["confirm"]["total"] == q["total"]
    assert agent.ui_hints("Done, it's on hold.", q, [], {"lead_id": 1}) == {}
