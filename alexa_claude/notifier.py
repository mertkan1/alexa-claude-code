"""Makes the Echo speak without being asked: "the job is done".

Alexa skills cannot start talking on their own, so this uses echo/echo.js (the alexa-remote2 library, logged
in with your Amazon account) to send the Echo a "speak" or a voice command. It also serves a local-only port
for the MCP tool server and for scripts that want to announce something (scripts/announce.py).
"""
import hmac
import json
import logging
import os
import secrets
import subprocess
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .config import NO_WINDOW, ROOT

log = logging.getLogger("bridge")


def is_quiet(hour, start, end):
    return (hour >= start or hour < end) if start > end else start <= hour < end


class Notifier:
    def __init__(self, conf, voice):
        self.conf, self.voice = conf, voice
        self.lock = threading.Lock()
        # A new secret on every start. Only processes on this computer that can read the state folder know it:
        # the MCP tool server gets it in its environment, scripts/announce.py reads the file.
        self.token = secrets.token_urlsafe(32)
        self.token_file = conf["state"] / "tools_token"
        self.token_file.write_text(self.token, encoding="ascii")
        try:
            os.chmod(self.token_file, 0o600)
        except OSError:
            pass

    def say(self, text, force=False, limit=600):
        text = " ".join(str(text).split())[:limit]
        if not text:
            return {"ok": False, "error": "empty text"}
        if is_quiet(datetime.now().hour, *self.conf["quiet_hours"]) and not force:
            log.info("quiet hours, not spoken: %s", text[:100])
            return {"ok": False, "error": "quiet hours"}
        with self.lock:
            if self.voice.local:
                self.voice.warm()  # an announcement can wait for a slow engine to start
                out = self.echo("speak-audio", f"{self.conf['public_url']}/audio/{self.voice.publish(text)}.mp3")
            else:
                out = self.echo("speak-text", text)
        log.info("announce %s: %s", out, text[:100])
        return out

    @staticmethod
    def echo(*args):
        try:
            r = subprocess.run(["node", str(ROOT / "echo" / "echo.js"), *args], capture_output=True, text=True,
                               encoding="utf-8", timeout=60, creationflags=NO_WINDOW)
        except (OSError, subprocess.SubprocessError) as e:
            return {"ok": False, "error": type(e).__name__}
        lines = [x for x in r.stdout.splitlines() if x.startswith('{"ok"')]
        return json.loads(lines[-1]) if lines else {"ok": False, "error": "echo.js gave no answer"}

    def command(self, text, delay=0):
        """Sends a voice command to the Echo, as if you had said it. echo.js accepts only a short allowlist."""
        def run():
            time.sleep(delay)
            log.info("echo command %r: %s", text, self.echo("command", text))
        threading.Thread(target=run, daemon=True).start()
        return True

    def serve(self, tool):
        notifier, port = self, self.conf["tools_port"]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                # The secret stops other users and web pages; the Host check also stops DNS rebinding.
                given = self.headers.get("X-Alexa-Claude-Token", "")
                if (self.path not in ("/announce", "/tool") or self.headers.get("Host") not in hosts
                        or not hmac.compare_digest(given.encode(), notifier.token.encode())):
                    self.send_error(403)
                    return
                try:
                    req = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 50000)))
                    if self.path == "/tool":
                        log.info("tool: %s", req["name"])
                        out = {"result": tool(req["name"], req.get("args") or {})}
                    else:
                        out = notifier.say(req.get("text", ""), bool(req.get("force")))
                except Exception as e:
                    log.exception("local port")
                    out = {"ok": False, "error": type(e).__name__}
                data = json.dumps(out, ensure_ascii=False).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        hosts.update({f"127.0.0.1:{server.server_port}", f"localhost:{server.server_port}"})
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server
