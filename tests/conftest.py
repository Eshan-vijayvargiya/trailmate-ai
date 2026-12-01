"""Shared test setup. Every test gets its own empty database, and the AI model is replaced by a
scripted stand-in, so the suite runs offline in seconds and gives the same result every time."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import accounts  # noqa: E402
import tools  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setattr(tools, "DB_PATH", tmp_path / "test.db")
    accounts.FAILS.clear()
    return tmp_path / "test.db"


def call(i, name, args):
    """One tool call, shaped like the model's response."""
    return {"id": f"c{i}", "function": {"name": name, "arguments": json.dumps(args)}}


class ScriptedLLM:
    """Stands in for Groq: hands back pre-written model messages in order and records what it was sent."""

    def __init__(self, *steps):
        self.steps, self.seen = list(steps), []

    def __call__(self, messages, api_key, use_tools=True):
        self.seen.append({"messages": [dict(m) for m in messages], "use_tools": use_tools})
        return self.steps.pop(0) if self.steps else {"content": "OK."}


def in_season(activity_id, min_days=10):
    """A valid future date when the activity runs, as YYYY-MM-DD."""
    return tools.next_date_in_season(tools.BY_ID[activity_id], min_days).isoformat()


def off_season(activity_id):
    """A future date in a month the activity does not run."""
    a, d = tools.BY_ID[activity_id], tools.today_ist()
    for k in range(1, 400):
        x = d + tools.timedelta(days=k)
        if x.month not in a["months"]:
            return x.isoformat()
    raise ValueError("activity runs all year")
