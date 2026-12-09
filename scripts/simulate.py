"""Tries the skill without an Echo, in Amazon's simulator (needs ask-cli logged in):

    python scripts/simulate.py "open home agent" "what are my sessions doing"

The simulator calls your real endpoint, so the bridge must be running. An answer that comes late is
delivered to your real Echo.
"""
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from alexa_claude import config  # noqa: E402

SKILL = config.load()["skill_ids"][0]


def ask(*a):
    r = subprocess.run(["npx", "-y", "ask-cli", "smapi", *a, "--skill-id", SKILL, "--stage", "development"],
                       capture_output=True, text=True, timeout=90, shell=sys.platform == "win32")
    try:
        return json.loads(r.stdout)
    except ValueError:
        return {"status": "CLI_ERROR", "raw": (r.stdout + r.stderr)[-600:]}


for i, text in enumerate(sys.argv[1:]):
    d = ask("simulate-skill", "--input-content", text, "--device-locale", "en-US",
            "--session-mode", "FORCE_NEW_SESSION" if i == 0 else "DEFAULT")
    sid = d.get("id")
    for _ in range(10):
        if not sid:
            break
        time.sleep(2)
        d = ask("get-skill-simulation", "--simulation-id", sid)
        if d.get("status") != "IN_PROGRESS":
            break
    res = d.get("result") or {}
    print(f"> {text}\n  {d.get('status')} {json.dumps(res.get('error') or d.get('raw') or '')}")
    for inv in (res.get("skillExecutionInfo") or {}).get("invocations") or []:
        print("  ", json.dumps(inv.get("invocationResponse", {}).get("body", {}).get("response", {}))[:500])
