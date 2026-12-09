import json
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "alexa_claude" / "tools_mcp.py"


def test_lists_tools():
    msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}]
    r = subprocess.run([sys.executable, str(SCRIPT)], input="\n".join(map(json.dumps, msgs)) + "\n",
                       capture_output=True, text=True, timeout=20)
    out = [json.loads(x) for x in r.stdout.splitlines()]
    assert out[0]["result"]["serverInfo"]["name"] == "bridge"
    names = {t["name"] for t in out[1]["result"]["tools"]}
    assert {"prepare_job", "start_job", "list_sessions", "web_search"} <= names
