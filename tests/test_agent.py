"""Offline tests: no API key needed.  Run from the repo root:  python tests/test_agent.py"""
import json
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
import tools  # noqa: E402

tools.DB_PATH = Path(__file__).parent / "test_leads.db"
tools.DB_PATH.unlink(missing_ok=True)
import agent  # noqa: E402

# --- tools ---
r = tools.search_activities(category="paragliding", near="Ahmedabad")
assert [a["id"] for a in r] == ["PRG-SAP"], r
assert all(a["price"] <= 2000 for a in tools.search_activities(max_price=2000, limit=8))
assert all("Mar" in a["season"] for a in tools.search_activities(query="trek", month="March", limit=8))
assert not any(a["id"] == "SKY-MYS" for a in tools.search_activities(age=12, limit=8, query="skydive"))
today = tools.today_ist()
raf_day = tools.next_date_in_season(tools.BY_ID["RAF-RSK"], 10).isoformat()
q = tools.make_quote("raf-rsk", 6, raf_day)
assert q["subtotal"] == 7200 and q["group_discount"] == 720 and q["total"] == 6480 and q["in_season"] and q["bookable"]
assert tools.make_quote("SKI-GUL", 1, f"{today.year + 1}-07-01")["in_season"] is False      # ski season is winter
past = tools.make_quote("PRG-BIR", 2, (today - timedelta(days=30)).isoformat())
assert "error" in past and "not a future date" in past["error"]                           # no bookings in the past
assert "error" in tools.make_quote("NOPE")
assert tools.clean_phone("+91 98765 43210") == "9876543210" and tools.clean_phone("12345") is None
soon_d = today + timedelta(days=10)
open_now = next(a for a in tools.ACTIVITIES if soon_d.month in a["months"] and a["price"] < 5000)
soon = soon_d.isoformat()
assert tools.score_lead(soon, 2, True)[0] == "hot"
assert tools.score_lead("", 5, True)[0] == "warm"
assert tools.score_lead("", 1, False)[0] == "cold"
bad = tools.create_lead("Riya", "123", "PRG-BIR")
assert "error" in bad
lead = tools.create_lead("Riya Shah", "9876543210", open_now["id"], soon, 2)
assert lead["temperature"] == "hot" and lead["total"] == open_now["price"] * 2 and "Riya" in lead["whatsapp_draft"]
assert lead["status"] == "on_hold" and lead["advance"] >= 500 and "on hold" in lead["whatsapp_draft"]
closed = next(a for a in tools.ACTIVITIES if soon_d.month not in a["months"])
assert "doesn't run" in tools.create_lead("Riya Shah", "9876543210", closed["id"], soon, 2)["error"]
assert "date" in tools.create_lead("Riya Shah", "9876543210", open_now["id"], "", 2)["error"]
assert tools.mark_paid(lead["lead_id"], "demo_x")["status"] == "confirmed"
ops = tools.ops_summary()
assert ops["metrics"]["hot"] == 1 and ops["leads"][0]["phone"] == "98xxxxxx10"


# --- agent loop with a fake model ---
def call(i, name, args):
    return {"id": f"c{i}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}


script = [
    {"content": "", "tool_calls": [call(1, "search_activities", {"category": "Rafting", "near": "Delhi"})]},
    {"content": "", "tool_calls": [call(2, "make_quote", {"activity_id": "RAF-RSK", "people": 3,
                                                          "travel_date": soon})]},
    {"content": "Rafting in Rishikesh for 3 is Rs 3,600. Shall I book it?"},
]
seen = []


def fake_llm(messages, key, use_tools):
    seen.append(messages)
    return script[len(seen) - 1]


out = agent.run_turn([], "rafting near Delhi for 3 people", "test-key", llm=fake_llm)
assert out["reply"].startswith("Rafting"), out
assert [s["tool"] for s in out["steps"]] == ["search_activities", "make_quote"]
assert "3,600" in out["steps"][1]["detail"] and out["cards"][0]["id"].startswith("RAF")
assert seen[1][-1]["role"] == "tool" and seen[2][-1]["name"] == "make_quote"

# booking turn creates a lead
script[:] = [{"content": "", "tool_calls": [call(3, "create_lead", {"name": "Dev", "phone": "9123456780",
                                                                    "activity_id": open_now["id"],
                                                                    "travel_date": soon, "people": 3})]},
             {"content": "Booked! We'll call you within 2 hours."}]
seen.clear()
out = agent.run_turn([], "yes book it, Dev 9123456780", "k", llm=fake_llm)
assert out["lead"]["temperature"] == "hot" and out["steps"][0]["tool"] == "create_lead"

# a bad tool argument doesn't crash the turn
script[:] = [{"content": "", "tool_calls": [{"id": "x", "function": {"name": "make_quote", "arguments": "{oops"}}]},
             {"content": "Which activity would you like a price for?"}]
seen.clear()
out = agent.run_turn([], "price?", "k", llm=fake_llm)
assert "Bad arguments" in out["steps"][0]["detail"] and out["reply"].startswith("Which")

# a model that never stops calling tools is cut off after 5 rounds
script[:] = [{"content": "", "tool_calls": [call(9, "search_activities", {"query": "beach"})]}] * 5 + \
            [{"content": "Here are beach options."}]
seen.clear()
out = agent.run_turn([], "beach", "k", llm=fake_llm)
assert len(out["steps"]) == 5 and out["reply"] == "Here are beach options."

tools.DB_PATH.unlink(missing_ok=True)
print("all TrailMate tests passed")
