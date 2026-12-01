"""Unit tests: the agent loop in agent.py with a scripted model instead of Groq."""
import agent
import tools
from conftest import ScriptedLLM, call, in_season

USER = {"name": "Asha Rao", "phone": "9876543210"}


def test_plain_reply_without_tools():
    llm = ScriptedLLM({"content": "Hello! Where would you like to go?"})
    out = agent.run_turn([], "hi", "k", llm=llm)
    assert out["reply"] == "Hello! Where would you like to go?" and out["steps"] == [] and out["lead"] is None


def test_tool_result_goes_back_to_the_model_and_cards_come_out():
    llm = ScriptedLLM({"content": "", "tool_calls": [call(1, "search_activities", {"category": "Rafting"})]},
                      {"content": "Two rafting trips found."})
    out = agent.run_turn([], "rafting", "k", llm=llm)
    assert [s["tool"] for s in out["steps"]] == ["search_activities"]
    assert out["cards"] and all(c["category"] == "Rafting" for c in out["cards"])
    last = llm.seen[1]["messages"][-1]
    assert last["role"] == "tool" and last["name"] == "search_activities" and "RAF-" in last["content"]


def test_bad_arguments_and_unknown_tools_become_errors_not_crashes():
    llm = ScriptedLLM({"content": "", "tool_calls": [{"id": "x", "function": {"name": "make_quote", "arguments": "{oops"}},
                                                     call(2, "teleport", {})]},
                      {"content": "Sorry, let me try that again."})
    out = agent.run_turn([], "quote", "k", llm=llm)
    assert "Bad arguments" in out["steps"][0]["detail"] and "Unknown tool" in llm.seen[1]["messages"][-1]["content"]
    assert out["reply"].startswith("Sorry")


def test_too_many_tool_rounds_forces_a_final_answer():
    endless = [{"content": "", "tool_calls": [call(i, "search_activities", {"query": "trek"})]} for i in range(agent.MAX_ROUNDS)]
    llm = ScriptedLLM(*endless, {"content": "Here are the treks."})
    out = agent.run_turn([], "trek", "k", llm=llm)
    assert out["reply"] == "Here are the treks." and llm.seen[-1]["use_tools"] is False


def test_system_prompt_knows_the_user_language_and_today():
    llm = ScriptedLLM({"content": "नमस्ते"})
    agent.run_turn([], "hi", "k", lang="hi", llm=llm, user=USER)
    system = llm.seen[0]["messages"][0]["content"]
    assert "Asha Rao" in system and "9876543210" in system and "ONLY in simple Hindi" in system
    assert tools.today_ist().isoformat() in system and "Never show activity ids" in system


def test_history_is_trimmed_to_the_last_turns():
    history = [{"role": "user", "content": f"m{i}"} for i in range(40)]
    llm = ScriptedLLM({"content": "ok"})
    agent.run_turn(history, "new", "k", llm=llm)
    sent = llm.seen[0]["messages"]
    assert len(sent) == 1 + agent.HISTORY + 1 and sent[-1]["content"] == "new"


def test_on_tool_is_told_about_every_call_and_its_errors_are_ignored():
    seen = []

    def on_tool(name, args, result):
        seen.append(name)
        raise RuntimeError("logging is down")

    llm = ScriptedLLM({"content": "", "tool_calls": [call(1, "make_quote", {"activity_id": "RAF-RSK", "people": 2})]},
                      {"content": "Rs 2,400 for two."})
    out = agent.run_turn([], "price", "k", llm=llm, on_tool=on_tool)
    assert seen == ["make_quote"] and out["quote"]["total"] == 2400 and out["reply"]


def test_describe_lines_for_the_steps_panel():
    q = tools.make_quote("RAF-RSK", 2)
    assert agent.describe("make_quote", {}, q) == "White-water rafting, 16 km x 2 = Rs 2,400"
    assert agent.describe("make_quote", {}, {"error": "No activity"}) == "No activity"
    assert agent.describe("search_activities", {"near": "Delhi", "limit": 3}, [1, 2]) == "2 match(es) for near=Delhi"


# ---------- buttons the website shows ----------
def test_calendar_when_the_agent_asks_for_a_date_in_english_or_hindi():
    cards = [tools.card(tools.BY_ID["PRG-SAP"])]
    for reply in ("Which date would you like?", "कौनसी तारीख़ आपको ठीक लगेगी?", "आप कब जाना चाहेंगे?"):
        ui = agent.ui_hints(reply, None, cards, None)
        assert ui["pick_date"]["activity_id"] == "PRG-SAP", reply


def test_generic_calendar_when_no_activity_is_known_yet():
    ui = agent.ui_hints("When are you planning to travel?", None, [], None)
    assert ui["pick_date"]["months"] == list(range(1, 13))


def test_confirm_buttons_only_for_a_bookable_quote():
    good = tools.make_quote("RAF-RSK", 2, in_season("RAF-RSK"))
    no_date = tools.make_quote("RAF-RSK", 2)
    assert agent.ui_hints("Shall I book it for you?", good, [], None)["confirm"]["total"] == 2400
    assert "confirm" not in agent.ui_hints("Shall I book it for you?", no_date, [], None)
    assert agent.ui_hints("Shall I book it?", good, [], {"lead_id": 1}) == {}       # already booked
    assert agent.ui_hints("Have fun!", good, [], None) == {}                          # not asking anything


# ---------- staying inside Groq's free limits (8,000 tokens a minute per model) ----------
class FakeResponse:
    def __init__(self, status, headers=None, message=None):
        self.status_code, self.headers = status, headers or {}
        self.text = '{"error": {"message": "Rate limit reached in organization org_123"}}'
        self._message = message or {"content": "hello"}

    def json(self):
        return {"choices": [{"message": self._message}]}


def fake_groq(monkeypatch, *responses):
    sent, waits, queue = [], [], list(responses)

    def post(url, headers=None, json=None, timeout=None):
        sent.append(json["model"])
        return queue.pop(0)

    monkeypatch.setattr(agent.requests, "post", post)
    monkeypatch.setattr(agent.time, "sleep", waits.append)
    return sent, waits


def test_rate_limit_waits_briefly_and_retries(monkeypatch):
    sent, waits = fake_groq(monkeypatch, FakeResponse(429, {"retry-after": "2"}), FakeResponse(200))
    assert agent.groq_chat([], "k")["content"] == "hello"
    assert sent == [agent.MODELS[0]] * 2 and waits == [2.0]


def test_rate_limit_switches_to_the_backup_model(monkeypatch):
    sent, waits = fake_groq(monkeypatch, FakeResponse(429, {"x-ratelimit-reset-tokens": "1m3.5s"}), FakeResponse(200))
    agent.groq_chat([], "k")
    assert sent == agent.MODELS[:2] and waits == []


def test_all_models_busy_gives_a_friendly_wait_time(monkeypatch):
    busy = [FakeResponse(429, {"retry-after": "40"}) for _ in range(4)]
    fake_groq(monkeypatch, *busy)
    try:
        agent.groq_chat([], "k")
        assert False, "should report busy"
    except agent.Busy as e:
        assert e.wait == 40 and "40 seconds" in str(e) and "org_" not in str(e)


def test_other_errors_do_not_leak_account_details(monkeypatch):
    fake_groq(monkeypatch, FakeResponse(500))
    try:
        agent.groq_chat([], "k")
        assert False
    except RuntimeError as e:
        assert "500" in str(e) and "org_" not in str(e)


def test_prompt_and_tool_results_stay_small():
    system = agent.SYSTEM.format(today="2026-12-01", lang_hint="x")
    assert len(system) < 3000                                    # about 750 tokens
    llm = ScriptedLLM({"content": "", "tool_calls": [call(1, "search_activities", {"limit": 8})]}, {"content": "ok"})
    agent.run_turn([], "show me everything", "k", llm=llm)
    sent = llm.seen[1]["messages"][-1]["content"]
    assert '"note"' not in sent and '"near"' not in sent and len(sent) < 1600


def test_replies_come_back_without_markdown_symbols():                # TDD: seen live in a Hindi reply
    raw = "आपके बजट में दो विकल्प हैं:\n\n\n1. **Scuba at Grande Island** – ₹3500\n* __Havelock__ dive – ₹4500\n- Ask me"
    out = agent.run_turn([], "scuba", "k", llm=ScriptedLLM({"content": raw}))
    assert "*" not in out["reply"] and "__" not in out["reply"] and "\n\n\n" not in out["reply"]
    assert "Scuba at Grande Island" in out["reply"] and "• Havelock dive" in out["reply"] and "• Ask me" in out["reply"]
