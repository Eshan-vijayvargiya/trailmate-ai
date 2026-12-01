"""Integration tests: a whole conversation through the agent, the real tools, the database and the
accounts log together (only the AI model is scripted). Checks what ends up stored, not just replies."""
import accounts
import agent
import tools
from conftest import ScriptedLLM, call, in_season


def chat(history, message, llm, user):
    """One turn the way the server runs it: agent -> tools -> activity log, then the website buttons."""
    out = agent.run_turn(history, message, "k", llm=llm, user=user,
                         on_tool=lambda n, a, r: accounts.log_tool(user["id"], n, a, r))
    history += [{"role": "user", "content": message}, {"role": "assistant", "content": out["reply"]}]
    return out


def new_user(name, phone, consent=True):
    return accounts.user_from_token(accounts.signup(name, phone, "secret1", consent_call=consent)["token"])


def test_search_quote_confirm_book_end_to_end():
    user, history, day = new_user("Asha Rao", "9876543210"), [], in_season("PRG-SAP", 20)
    llm = ScriptedLLM(
        {"content": "", "tool_calls": [call(1, "search_activities", {"query": "paragliding", "near": "Ahmedabad"})]},
        {"content": "Tandem paragliding in Saputara is Rs 2,500 each. Which date would you like?"},
        {"content": "", "tool_calls": [call(2, "make_quote", {"activity_id": "PRG-SAP", "people": 2, "travel_date": day})]},
        {"content": "That's Rs 5,000 for 2. Shall I book it?"},
        {"content": "", "tool_calls": [call(3, "create_lead", {"name": user["name"], "phone": user["phone"],
                                                               "activity_id": "PRG-SAP", "travel_date": day, "people": 2})]},
        {"content": "Request sent. Our team will call you to confirm."},
    )
    t1 = chat(history, "Paragliding near Ahmedabad", llm, user)
    assert [c["id"] for c in t1["cards"]] == ["PRG-SAP"]
    assert agent.ui_hints(t1["reply"], None, t1["cards"], None)["pick_date"]["activity_id"] == "PRG-SAP"

    t2 = chat(history, f"My date is {day}, 2 people", llm, user)
    assert t2["quote"]["bookable"] and t2["quote"]["total"] == 5000
    assert agent.ui_hints(t2["reply"], t2["quote"], t2["cards"], None)["confirm"]["total"] == 5000

    t3 = chat(history, "Yes, book it", llm, user)
    assert t3["lead"]["status"] == "requested" and agent.ui_hints(t3["reply"], t2["quote"], [], t3["lead"]) == {}

    # what was stored
    with accounts._db() as con:
        kinds = [r["kind"] for r in con.execute("SELECT kind FROM activity ORDER BY id")]
        lead = dict(con.execute("SELECT * FROM leads").fetchone())
    assert kinds == ["search", "quote", "lead"]
    assert (lead["phone"], lead["activity_id"], lead["travel_date"], lead["people"], lead["total"]) == \
           ("9876543210", "PRG-SAP", day, 2, 5000)
    assert tools.ops_summary()["leads"][0]["phone"] == "98xxxxxx10"
    assert accounts.callback_list()["stats"]["booked"] == 1 and accounts.callback_list()["rows"] == []
    # the model saw the conversation so far on the last turn
    assert len(llm.seen[-1]["messages"]) > 6


def test_a_past_date_never_becomes_a_booking():
    user, history = new_user("Ravi K", "9123456780"), []
    llm = ScriptedLLM(
        {"content": "", "tool_calls": [call(1, "create_lead", {"name": "Ravi K", "phone": "9123456780",
                                                               "activity_id": "RAF-RSK", "travel_date": "2020-03-15",
                                                               "people": 2})]},
        {"content": "15 March 2020 has passed. Did you mean next year?"},
    )
    out = chat(history, "Book rafting on 15 March", llm, user)
    tool_reply = llm.seen[1]["messages"][-1]["content"]
    assert out["lead"] is None and "not a future date" in tool_reply
    assert tools.ops_summary()["metrics"]["leads"] == 0


def test_people_who_did_not_book_land_on_the_call_back_list():
    browser, history = new_user("Meera P", "9000000011"), []
    llm = ScriptedLLM({"content": "", "tool_calls": [call(1, "search_activities", {"category": "Scuba", "max_price": "5000"})]},
                      {"content": "Here are scuba options under Rs 5,000."})
    chat(history, "scuba under 5000", llm, browser)
    new_user("No Calls", "9000000012", consent=False)
    rows = accounts.callback_list()["rows"]
    assert [(r["name"], r["stage"], r["interest"]) for r in rows] == [
        ("Meera P", "Searched only", "Searched: Scuba under Rs 5,000")]
