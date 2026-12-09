"""Makes the Echo say something, from any script or scheduled task on this computer.

    python scripts/announce.py "The render is done"
    python scripts/announce.py --force "Even during quiet hours"
"""
import argparse
import json
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from alexa_claude import config  # noqa: E402

p = argparse.ArgumentParser()
p.add_argument("text")
p.add_argument("--force", action="store_true", help="speak during quiet hours too")
a = p.parse_args()
conf = config.load()
port, token = conf["tools_port"], (conf["state"] / "tools_token").read_text(encoding="ascii").strip()
req = urllib.request.Request(f"http://127.0.0.1:{port}/announce", json.dumps({"text": a.text, "force": a.force}).encode(),
                             {"Content-Type": "application/json", "X-Alexa-Claude-Token": token})
out = json.load(urllib.request.urlopen(req, timeout=120))
print(json.dumps(out))
sys.exit(0 if out.get("ok") else 1)
