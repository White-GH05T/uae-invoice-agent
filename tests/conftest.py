import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from invoice_agent.llm import OfflineModel, Step, ToolCall, Usage
from invoice_agent.store import Store

ROOT = Path(__file__).resolve().parent.parent
CASES = {c["id"]: c for c in map(json.loads, (ROOT / "evals/invoices.jsonl").read_text("utf-8").splitlines())}
TODAY = date(2026, 12, 28)


@pytest.fixture
def store():
    s = Store()
    s.seed()
    yield s
    s.close()


@pytest.fixture
def offline():
    return OfflineModel()


def document(situation: str, layout: str = "standard") -> bytes:
    return CASES[f"{situation} / {layout}"]["document"].encode()


class ScriptedModel(OfflineModel):
    """Reads like the offline model, then plays back the tool calls a test gives it."""

    name = "scripted"

    def __init__(self, *turns):
        self.turns = list(turns)
        self.seen = []

    def step(self, system, messages, tools):
        self.seen.append(json.loads(json.dumps(messages, default=str)))
        calls = [ToolCall(f"c{i}", name, args) for i, (name, args) in enumerate(self.turns.pop(0))]
        return Step(
            [{"type": "tool_use", "id": c.id, "name": c.name, "input": c.input} for c in calls], calls, Usage(10, 5)
        )


def block(**values):
    return SimpleNamespace(**values)
