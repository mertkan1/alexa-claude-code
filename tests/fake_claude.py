"""Stands in for the claude CLI in tests. Chat: answers "echo: <text>", sleeps when the text says slow.
One-shot (-p with --output-format json): reads the task and ends with a SPOKEN line."""
import json
import sys
import time

args = sys.argv[1:]
if "--input-format" in args:
    for line in sys.stdin:
        text = json.loads(line)["message"]["content"]
        if "slow" in text:
            time.sleep(3)
        print(json.dumps({"type": "system", "subtype": "init"}), flush=True)
        print(json.dumps({"type": "result", "result": f"echo: {text}", "is_error": False}), flush=True)
else:
    task = sys.stdin.read()
    if "sleep" in task:
        time.sleep(2)
    print(json.dumps({"type": "result", "is_error": False,
                      "result": f"Did it.\nSPOKEN: Finished {task[:20]}.", "args": args}))
