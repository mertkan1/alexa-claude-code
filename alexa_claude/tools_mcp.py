"""MCP server (stdio) that gives the voice conversation its tools.

The work happens in the bridge; this file only carries calls between Claude Code and the bridge's local port.
Standalone on purpose: Claude Code starts it with the plain script path.
"""
import json
import os
import sys
import urllib.request

PORT = int(os.environ.get("ALEXA_CLAUDE_TOOLS_PORT", "8796"))
# Only the path travels on the command line; the secret stays in the bridge's private state folder.
TOKEN_FILE = os.environ.get("ALEXA_CLAUDE_TOOLS_TOKEN_FILE", "")
S = {"type": "string"}
B = {"type": "boolean"}
TOOLS = {
    "list_sessions": ("Lists the Claude Code sessions on this computer and the jobs started by voice, with status. "
                      "query: optional words to filter by (looks back 30 days instead of 4).", {"query": S}, []),
    "read_session": ("Reads the last messages of a session or a voice job.", {"id": S}, ["id"]),
    "prepare_job": ("Drafts a job for the computer. Does NOT start it. task is the only context the new session gets: "
                    "write the request, everything relevant you know, and what done looks like. "
                    "continue_id: id of a finished voice job to continue.",
                    {"title": S, "task": S, "continue_id": S}, ["title", "task"]),
    "start_job": ("Starts the last draft. Call only after the owner said yes in a later sentence.", {}, []),
    "stop_job": ("Stops a running voice job.", {"id": S}, ["id"]),
    "remember": ("Adds one lasting fact to your memory.", {"fact": S}, ["fact"]),
    "list_media": ("Lists the audio files that can be played on the Echo.", {}, []),
    "play": ("Plays one of the audio files on the Echo. request: English words from its name.", {"request": S}, ["request"]),
    "web_search": ("Searches the web and returns a short answer (weather, news, current facts). "
                   "Put only the question in it, no private details.", {"question": S}, ["question"]),
    "set_notifications": ("Turns spoken announcements about finished Claude Code sessions on or off.", {"on": B}, ["on"]),
}


def token():
    with open(TOKEN_FILE, encoding="ascii") as f:  # read per call: the bridge writes a new secret on every start
        return f.read().strip()


def call(name, args):
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}/tool", json.dumps({"name": name, "args": args}).encode(),
                                 {"Content-Type": "application/json", "X-Alexa-Claude-Token": token()})
    return json.load(urllib.request.urlopen(req, timeout=150))["result"]


def main():
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    for line in sys.stdin:
        try:
            m = json.loads(line)
        except ValueError:
            continue
        if "id" not in m:
            continue
        method, r = m.get("method"), {}
        if method == "initialize":
            r = {"protocolVersion": m["params"]["protocolVersion"], "capabilities": {"tools": {}},
                 "serverInfo": {"name": "bridge", "version": "1"}}
        elif method == "tools/list":
            r = {"tools": [{"name": k, "description": d, "inputSchema": {"type": "object", "properties": p, "required": req}}
                           for k, (d, p, req) in TOOLS.items()]}
        elif method == "tools/call":
            try:
                text = str(call(m["params"]["name"], m["params"].get("arguments") or {}))
                r = {"content": [{"type": "text", "text": text}]}
            except Exception as e:
                r = {"content": [{"type": "text", "text": f"Tool failed: {type(e).__name__}"}], "isError": True}
        print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": r}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
