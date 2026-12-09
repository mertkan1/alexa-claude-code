import json
import sys
from pathlib import Path

from alexa_claude import config, server
from alexa_claude.jobs import Sessions

HERE = Path(__file__).resolve().parent


def test_local_voice_plays_mp3(conf, tmp_path):
    c = json.loads((tmp_path / "config.json").read_text())
    c["voice"] = {"engine": "command", "command": [sys.executable, str(HERE / "fake_tts.py"), "{wav}"]}
    (tmp_path / "config.json").write_text(json.dumps(c))
    b = server.Bridge(config.load(tmp_path / "config.json"))
    out = b.speak("Merhaba")
    ssml = out["response"]["outputSpeech"]["ssml"]
    assert ssml.startswith('<speak><audio src="https://example.test/audio/')
    name = ssml.split("/audio/")[1].split(".mp3")[0]
    assert b.voice.get(name)[:3] in (b"ID3", b"\xff\xfb", b"\xff\xf3") or b.voice.get(name)[0] == 0xFF


def test_sessions_list_and_read(conf):
    d = conf["state"].parent / "projects" / "C--work-site"
    d.mkdir(parents=True)
    sid = "0b9c3b7e-1111-2222-3333-444455556666"
    lines = [{"type": "user", "message": {"role": "user", "content": "Fix the login page"}},
             {"type": "custom-title", "customTitle": "Login fix", "sessionId": sid},
             {"type": "assistant", "message": {"content": [{"type": "text", "text": "Fixed it."}], "stop_reason": "end_turn"}}]
    f = d / f"{sid}.jsonl"
    f.write_text("\n".join(map(json.dumps, lines)), encoding="utf-8")
    s = Sessions(conf)
    info = s.describe(f)
    assert info["title"] == "Login fix" and info["last_message"] == "Fixed it."
    assert "Owner: Fix the login page" in s.read(sid) and s.finished_turn(f)
