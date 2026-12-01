"""Unit tests: customer accounts, consent and the call-back list in accounts.py."""
import time

import pytest

import accounts
import tools
from conftest import in_season


def signup(name="Asha Rao", phone="9876543210", password="secret1", **kw):
    return accounts.signup(name, phone, password, **kw)


def test_signup_then_login():
    out = signup(email="asha@example.com", consent_call=True)
    assert out["user"] == {"name": "Asha Rao", "phone": "9876543210", "email": "asha@example.com",
                           "consent_call": True, "since": out["user"]["since"]}
    assert accounts.user_from_token(out["token"])["name"] == "Asha Rao"
    assert accounts.login("+91 98765 43210", "secret1")["user"]["name"] == "Asha Rao"


@pytest.mark.parametrize("kwargs, message", [
    ({"name": " "}, "name"), ({"phone": "123"}, "mobile"), ({"password": "12345"}, "6 characters"),
    ({"email": "not-an-email"}, "email"),
])
def test_signup_rejects_bad_input(kwargs, message):
    with pytest.raises(accounts.AuthError, match=message):
        signup(**kwargs)


def test_one_account_per_number():
    signup()
    with pytest.raises(accounts.AuthError, match="already has an account"):
        signup(name="Someone Else")


def test_passwords_and_tokens_are_never_stored_in_plain_text():
    out = signup(password="hunter22")
    with accounts._db() as con:
        user = dict(con.execute("SELECT * FROM users").fetchone())
        tokens = [r[0] for r in con.execute("SELECT token FROM tokens")]
    assert "hunter22" not in str(user) and out["token"] not in tokens and len(user["salt"]) == 32


def test_wrong_password_and_lockout_after_five_tries():
    signup()
    for _ in range(5):
        with pytest.raises(accounts.AuthError, match="Wrong"):
            accounts.login("9876543210", "nope!!")
    with pytest.raises(accounts.AuthError, match="Too many"):
        accounts.login("9876543210", "secret1")          # even the right password waits now


def test_logout_and_expired_tokens(monkeypatch):
    out = signup()
    accounts.logout(out["token"])
    assert accounts.user_from_token(out["token"]) is None
    fresh = accounts.login("9876543210", "secret1")["token"]
    monkeypatch.setattr(time, "time", lambda: 10 ** 12)    # far in the future
    assert accounts.user_from_token(fresh) is None and accounts.user_from_token("") is None


def test_consent_can_be_turned_off():
    user = accounts.user_from_token(signup(consent_call=True)["token"])
    assert accounts.set_consent(user, False)["consent_call"] is False


def test_delete_my_data_removes_account_activity_and_bookings():
    out = signup(consent_call=True)
    user = accounts.user_from_token(out["token"])
    accounts.log_tool(user["id"], "search_activities", {"category": "Rafting"}, tools.search_activities(category="Rafting"))
    tools.create_lead("Asha Rao", "9876543210", "RAF-RSK", in_season("RAF-RSK"), 2)
    accounts.delete_account(user)
    with accounts._db() as con:
        left = [con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("users", "tokens", "activity", "leads")]
    assert left == [0, 0, 0, 0] and accounts.user_from_token(out["token"]) is None


def test_describe_search_reads_like_a_sentence():
    assert accounts.describe_search({"category": "Scuba", "max_price": 5000}) == "Scuba under Rs 5,000"
    assert accounts.describe_search({"query": "rafting", "near": "Delhi", "month": "March"}) == "rafting near Delhi in March"
    assert accounts.describe_search({}) == "the catalogue"


def test_call_back_list_order_consent_and_masking():
    quoted = accounts.user_from_token(signup("Kiran Q", "9000000001", consent_call=True)["token"])
    searched = accounts.user_from_token(signup("Sam S", "9000000002", consent_call=True)["token"])
    signup("Nina N", "9000000003", consent_call=True)                          # signed up only
    signup("Ved V", "9000000004", consent_call=False)                          # said no to calls
    signup("Bina B", "9000000005", consent_call=True)                          # booked
    args = {"activity_id": "PRG-BIR", "people": 2, "travel_date": in_season("PRG-BIR", 40)}
    accounts.log_tool(quoted["id"], "make_quote", args, tools.make_quote(**args))
    accounts.log_tool(searched["id"], "search_activities", {"category": "Scuba"}, tools.search_activities(category="Scuba"))
    tools.create_lead("Bina B", "9000000005", "RAF-RSK", in_season("RAF-RSK"), 2)

    out = accounts.callback_list()
    assert [(r["name"], r["stage"]) for r in out["rows"]] == [
        ("Kiran Q", "Quoted, not booked"), ("Sam S", "Searched only"), ("Nina N", "Signed up only")]
    assert out["stats"] == {"signed_up": 5, "consented": 4, "booked": 1, "to_call": 3}
    assert out["rows"][0]["phone"] == "90xxxxxx01" and "Tandem paragliding" in out["rows"][0]["opener"]
    assert accounts.callback_list(reveal=True)["rows"][0]["phone"] == "9000000001"


def test_demo_customers_are_seeded_once():
    accounts.seed_demo_users()
    accounts.seed_demo_users()
    assert accounts.callback_list()["stats"]["signed_up"] == 4
