import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from alexa_claude import config  # noqa: E402

HERE = Path(__file__).resolve().parent


@pytest.fixture
def conf(tmp_path):
    (tmp_path / "media" / "loop").mkdir(parents=True)
    (tmp_path / "projects").mkdir()
    c = {
        "skill_ids": ["amzn1.ask.skill.test"],
        "public_url": "https://example.test",
        "claude": [sys.executable, str(HERE / "fake_claude.py")],
        "state_dir": str(tmp_path / "state"),
        "media_dir": str(tmp_path / "media"),
        "claude_projects_dir": str(tmp_path / "projects"),
        "verify_signature": False,
        "answer_wait_seconds": 1.5,
        "quiet_hours": [0, 0],
        "port": 0,
        "tools_port": 0,
        "jobs": {"workdir": str(tmp_path), "disallowed_tools": []},
    }
    f = tmp_path / "config.json"
    f.write_text(json.dumps(c), encoding="utf-8")
    return config.load(f)
