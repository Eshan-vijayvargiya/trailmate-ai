"""Unit tests: the business rules in tools.py, one function at a time (no AI, no network)."""
from datetime import date, datetime, timedelta

import tools
from conftest import in_season, off_season


# ---------- search ----------
def test_search_filters_by_category_and_city():
    assert [a["id"] for a in tools.search_activities(category="paragliding", near="Ahmedabad")] == ["PRG-SAP"]


def test_search_respects_budget_month_and_age():
    assert all(a["price"] <= 2000 for a in tools.search_activities(max_price=2000, limit=8))
    assert all("Mar" in a["season"] for a in tools.search_activities(query="trek", month="March", limit=8))
    assert "SKY-MYS" not in [a["id"] for a in tools.search_activities(query="skydive", age=12, limit=8)]


def test_search_drops_unrelated_results_when_words_match():
    ids = [a["id"] for a in tools.search_activities(query="paragliding", limit=8)]
    assert ids and all(tools.BY_ID[i]["category"] == "Paragliding" for i in ids)


def test_search_limit_is_kept_between_1_and_8():
    assert len(tools.search_activities(limit=50)) == 8 and len(tools.search_activities(limit=0)) >= 1


def test_search_and_quote_accept_numbers_written_as_text():          # TDD: the model sometimes sends text
    assert all(a["price"] <= 5000 for a in tools.search_activities(max_price="₹5,000", limit=8))
    assert len(tools.search_activities(limit="3")) == 3
    assert tools.make_quote("RAF-RSK", "2 people")["people"] == 2
    assert tools.create_lead("Riya", "9876543210", "RAF-RSK", in_season("RAF-RSK"), "3 people")["total"] == 3600


# ---------- small helpers ----------
def test_month_number_reads_names_numbers_and_dates():
    assert [tools.month_number(x) for x in ("March", "mar", 3, "3", "2027-03-14")] == [3] * 5
    assert tools.month_number("") is None and tools.month_number(13) is None and tools.month_number("xyz") is None


def test_parse_date_only_accepts_iso_dates():
    assert tools.parse_date("2027-03-15") == date(2027, 3, 15)
    assert tools.parse_date("15/03/2027") is None and tools.parse_date("") is None


def test_clean_phone_accepts_common_indian_formats():               # TDD: a leading 0 used to be rejected
    for raw in ("9876543210", "+91 98765 43210", "+91-98765-43210", "09876543210", "919876543210"):
        assert tools.clean_phone(raw) == "9876543210", raw
    for bad in ("12345", "5876543210", "98765432100", None):
        assert tools.clean_phone(bad) is None, bad


def test_mask_hides_the_middle_of_a_number():
    assert tools.mask("9876543210") == "98xxxxxx10" and tools.mask("") == ""


# ---------- quotes, dates and seasons ----------
def test_quote_applies_group_discount_from_six_people():
    six = tools.make_quote("RAF-RSK", 6, in_season("RAF-RSK"))
    five = tools.make_quote("RAF-RSK", 5, in_season("RAF-RSK"))
    assert (six["subtotal"], six["group_discount"], six["total"]) == (7200, 720, 6480)
    assert five["group_discount"] == 0 and five["total"] == 6000


def test_quote_refuses_past_dates_and_suggests_next_year():
    today = tools.today_ist()
    past = (today - timedelta(days=30)).isoformat()
    err = tools.make_quote("PRG-BIR", 2, past)["error"]
    assert "not a future date" in err and str(today.year + (1 if (today - timedelta(days=30)).year == today.year else 0)) in err


def test_quote_flags_off_season_dates_as_not_bookable():
    q = tools.make_quote("SKI-GUL", 1, off_season("SKI-GUL"))
    assert q["in_season"] is False and q["bookable"] is False and "outside the season" in q["note"]


def test_quote_without_date_asks_for_one():
    q = tools.make_quote("RAF-RSK", 2)
    assert q["bookable"] is False and "Ask for a travel date" in q["note"]


def test_quote_unknown_activity_and_bad_date_format():
    assert "error" in tools.make_quote("NOPE")
    assert "YYYY-MM-DD" in tools.make_quote("RAF-RSK", 2, "15 March")["error"]


def test_season_status_and_next_open():
    bir = tools.BY_ID["PRG-BIR"]                       # Mar-May and Oct-Nov
    assert tools.season_status(bir, date(2026, 12, 1)) == "closed now; next season opens March 2027"
    assert tools.season_status(bir, date(2027, 4, 2)) == "open now"
    assert tools.next_open(bir, date(2026, 12, 1)) == date(2027, 3, 1)


def test_past_date_error_handles_29_february():
    assert "2029-03-01" in tools.past_date_error(date(2028, 2, 29), date(2028, 6, 1))


# ---------- leads ----------
def test_score_lead_boundaries():
    today = date(2027, 1, 1)
    assert tools.score_lead("2027-01-31", 2, True, today)[0] == "hot"          # 30 days
    assert tools.score_lead("2027-02-01", 2, True, today)[0] == "warm"         # 31 days
    assert tools.score_lead("", 4, True, today)[0] == "warm"                   # group, no date
    assert tools.score_lead("2027-01-05", 2, False, today)[0] == "cold"        # no phone


def test_followups_are_never_in_the_past_and_in_time_order():         # TDD: trip tomorrow used to schedule yesterday
    now = datetime(2027, 3, 10, 18, 0)
    for temp, trip in (("hot", "2027-03-11"), ("warm", "2027-05-01"), ("hot", "2027-03-25")):
        plan = tools.followup_plan(temp, trip, now)
        dues = [p["due"] for p in plan]
        assert all(d >= now.strftime("%Y-%m-%d %H:%M") for d in dues), (temp, trip, dues)
        assert dues == sorted(dues), dues
    assert tools.followup_plan("hot", "2027-03-25", now)[0] == {"task": "Call back", "due": "2027-03-10 20:00"}


def test_create_lead_checks_every_input():
    good = in_season("RAF-RSK")
    assert "phone" in tools.create_lead("Riya", "123", "RAF-RSK", good, 2)["error"]
    assert "name" in tools.create_lead(" ", "9876543210", "RAF-RSK", good, 2)["error"]
    assert "date" in tools.create_lead("Riya", "9876543210", "RAF-RSK", "", 2)["error"]
    assert "not a future date" in tools.create_lead("Riya", "9876543210", "RAF-RSK", "2020-01-01", 2)["error"]
    assert "doesn't run" in tools.create_lead("Riya", "9876543210", "SKI-GUL", off_season("SKI-GUL"), 2)["error"]
    assert "No activity" in tools.create_lead("Riya", "9876543210", "NOPE", good, 2)["error"]


def test_create_lead_saves_a_request_not_a_confirmed_booking():
    lead = tools.create_lead("Riya Shah", "+91 98765 43210", "RAF-RSK", in_season("RAF-RSK"), 2)
    assert lead["status"] == "requested" and lead["total"] == 2400
    assert "confirm" in lead["say_to_customer"] and "Do not call it confirmed" in lead["say_to_customer"]
    assert "Riya" in lead["whatsapp_draft"] and "call you" in lead["whatsapp_draft"]
    ops = tools.ops_summary()
    assert ops["metrics"]["leads"] == 1 and ops["leads"][0]["phone"] == "98xxxxxx10"


def test_demo_leads_are_seeded_once():
    tools.seed_demo_leads()
    tools.seed_demo_leads()
    assert tools.ops_summary()["metrics"]["leads"] == 3
