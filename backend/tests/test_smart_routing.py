"""Hard questions go to the stronger model; easy ones stay on the fast, low-cost one."""

from app.core import config
from app.services import llm, rag


def test_hard_questions_are_spotted():
    assert rag.hard("What's the difference between a cleaning and a deep cleaning?")
    assert rag.hard("Which one is better for kids, the sealant or the fluoride?")
    assert rag.hard("What if I'm late? And do you charge for that?")
    assert not rag.hard("Are you open Sunday?")
    assert not rag.hard("How much is a cleaning?")


def _calls(monkeypatch, replies):
    calls = []

    def fake(system, user, max_tokens=400, smart=False):
        calls.append(smart)
        return replies[len(calls) - 1]

    monkeypatch.setattr(llm, "generate", fake)
    monkeypatch.setattr(llm, "smart_available", lambda: True)
    monkeypatch.setattr(rag, "_prompt", lambda *a, **k: ("system", "user", 300))
    return calls


def test_easy_question_uses_the_fast_model(monkeypatch):
    calls = _calls(monkeypatch, ["We're open Sunday."])
    assert rag._write(None, "Open Sunday.", "Are you open Sunday?", "chat", []) == "We're open Sunday."
    assert calls == [False]


def test_hard_question_uses_the_strong_model(monkeypatch):
    calls = _calls(monkeypatch, ["A deep cleaning goes below the gumline; a regular one doesn't."])
    q = "What's the difference between a cleaning and a deep one?"
    rag._write(None, "Deep cleaning goes below the gumline.", q, "chat", [])
    assert calls == [True]


def test_fast_model_unsure_gets_a_second_try(monkeypatch):
    calls = _calls(monkeypatch, ["UNKNOWN", "Yes, walk-ins are welcome before noon."])
    out = rag._write(None, "Walk-ins welcome before noon.", "Do you take walk-ins?", "chat", [])
    assert out == "Yes, walk-ins are welcome before noon." and calls == [False, True]


def test_phone_calls_never_wait_for_the_slower_model(monkeypatch):
    calls = _calls(monkeypatch, ["UNKNOWN"])
    assert rag._write(None, "x", "What's the difference between A and B?", "voice", []) == "UNKNOWN"
    assert calls == [False]


def test_strong_model_is_sent_and_costs_more(monkeypatch):
    sent, recorded = [], []

    class R:
        def raise_for_status(self):
            pass

        def json(self):
            return {"content": [{"text": "ok"}], "usage": {"input_tokens": 100, "output_tokens": 10}}

    monkeypatch.setattr(config, "LLM_PROVIDER", "anthropic")
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "test")
    monkeypatch.setattr(config, "SMART_ROUTING", True)
    monkeypatch.setattr(llm.httpx, "post", lambda url, **kw: sent.append(kw["json"]["model"]) or R())
    monkeypatch.setattr(llm, "_record", lambda i, o, f=1.0: recorded.append(f))
    llm.generate("s", "u")
    llm.generate("s", "u", smart=True)
    assert sent == [config.ANTHROPIC_MODEL, config.ANTHROPIC_SMART_MODEL]
    assert recorded == [1.0, config.SMART_COST_FACTOR]
    monkeypatch.setattr(config, "SMART_ROUTING", False)
    llm.generate("s", "u", smart=True)
    assert sent[-1] == config.ANTHROPIC_MODEL
