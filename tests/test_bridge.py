import json
import time

from alexa_claude import server
from alexa_claude.jobs import spoken_line


def intent(text, sid="s1"):
    return {"request": {"type": "IntentRequest", "intent": {"name": "ChatIntent", "slots": {"text": {"value": text}}}},
            "session": {"sessionId": sid}}


def speech(out):
    return out["response"].get("outputSpeech", {}).get("ssml", "")


def test_conversation_and_late_answer(conf, monkeypatch):
    b = server.Bridge(conf)
    commands = []
    monkeypatch.setattr(b.notifier, "command", lambda text, delay=0: commands.append(text))
    out = b.handle({"request": {"type": "LaunchRequest"}, "session": {"sessionId": "s1"}})
    assert "Hi" in speech(out) and not out["response"]["shouldEndSession"]
    out = b.handle(intent("hello there"))
    assert "echo: hello there" in speech(out)
    # Too slow for Alexa: the session ends, the skill is opened again and the answer spoken
    out = b.handle(intent("a slow question"))
    assert "look into that" in speech(out) and out["response"]["shouldEndSession"]
    for _ in range(50):
        if commands:
            break
        time.sleep(0.1)
    assert commands == ["open home agent"]
    out = b.handle({"request": {"type": "LaunchRequest"}, "session": {"sessionId": "s2"}})
    assert "echo: a slow question" in speech(out)


def test_job_needs_a_later_confirmation(conf, monkeypatch):
    b = server.Bridge(conf)
    said = []
    monkeypatch.setattr(b.notifier, "say", lambda text, force=False, limit=600: said.append(text) or {"ok": True})
    b.chat.turns = 5
    assert "NOT started" in b.tool("prepare_job", {"title": "Report", "task": "write the report, sleep"})
    assert "not confirmed" in b.tool("start_job", {})
    b.chat.turns = 6
    assert b.tool("start_job", {}).startswith("Started")
    rows = json.loads(b.tool("list_sessions", {}))
    assert rows[0]["title"] == "Report" and rows[0]["status"] == "running"
    for _ in range(60):
        if said:
            break
        time.sleep(0.5)
    assert said and said[0].startswith("Report is done. Finished")


def test_stop_and_help(conf):
    b = server.Bridge(conf)
    out = b.handle({"request": {"type": "IntentRequest", "intent": {"name": "AMAZON.StopIntent"}}, "session": {"sessionId": "x"}})
    assert out["response"]["shouldEndSession"]


def test_spoken_line():
    assert spoken_line("work\n**SPOKEN: All good.**") == "All good."
    assert spoken_line("nothing") == ""
