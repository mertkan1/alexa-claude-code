"""Alexa endpoint: what you say to the Echo arrives here, Claude Code answers, the Echo speaks.

Alexa waits about 8 seconds for an answer. Short answers are spoken at once. For longer ones the Echo says
"let me look into that" and the session ends; when the answer is ready the bridge opens the skill again on
the Echo (a voice command through echo.js) and speaks it, with the microphone open for your next sentence.
"""
import json
import logging
import queue
import re
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from xml.sax.saxutils import escape

from . import alexa_verify
from .chat import DailyChat, web_search
from .jobs import Inbox, Jobs
from .media import Media, normal
from .notifier import Notifier
from .voice import Voice

log = logging.getLogger("bridge")


def response(speech=None, ssml=None, end=False, reprompt=None):
    r = {"shouldEndSession": end}
    if ssml or speech is not None:
        r["outputSpeech"] = {"type": "SSML", "ssml": ssml or "<speak>" + escape(speech) + "</speak>"}
    if reprompt and not end:
        r["reprompt"] = {"outputSpeech": {"type": "PlainText", "text": reprompt}}
    return {"version": "1.0", "sessionAttributes": {}, "response": r}


EMPTY = {"version": "1.0", "response": {}}
STOP_AUDIO = {"version": "1.0", "response": {"directives": [{"type": "AudioPlayer.Stop"}], "shouldEndSession": True}}


class Bridge:
    def __init__(self, conf):
        self.conf, self.ph = conf, conf["phrases"]
        self.wait_s = conf["answer_wait_seconds"]
        self.voice = Voice(conf)
        self.notifier = Notifier(conf, self.voice)
        self.inbox = Inbox(conf)
        self.media = Media(conf)
        self.ready = queue.Queue()  # late answers, spoken when the skill opens again
        self.chat = DailyChat(conf)
        self.jobs = Jobs(conf, self.announce)
        self.voice.precache([self.ph[k] for k in ("greeting", "looking", "busy", "warming", "bye", "help", "didnt_catch")])

    # ---- speaking
    def speak(self, text, end=False, reprompt=None, may_defer=True):
        reprompt = None if end else (reprompt or self.ph["reprompt"])
        if not self.voice.local:
            return response(text, end=end, reprompt=reprompt)
        if may_defer and not self.voice.can_speak_now(text):
            # A slow voice engine is still starting: say a cached phrase now, the answer when the engine is up.
            self.speak_when_voice_ready(text)
            text, end, reprompt = self.ph["warming"], True, None
        try:
            name = self.voice.publish(text)
        except Exception:
            log.exception("voice failed, using Alexa's voice")
            return response(text, end=end, reprompt=reprompt)
        return response(ssml=f'<speak><audio src="{self.conf["public_url"]}/audio/{name}.mp3"/></speak>',
                        end=end, reprompt=reprompt)

    def announce(self, text):
        """Speaks on the Echo now; during quiet hours or when it fails, keeps it for the next greeting."""
        if not self.notifier.say(text).get("ok"):
            self.inbox.put(text)

    def deliver_later(self, text):
        """Opens the skill on the Echo again so the answer is spoken with the microphone open."""
        self.ready.put(text)
        self.notifier.command(f"open {self.conf['invocation_name']}")
        for _ in range(24):
            time.sleep(0.5)
            if self.ready.empty():
                return
        try:
            text = self.ready.get_nowait()
        except queue.Empty:
            return
        if not self.notifier.say(text, force=True, limit=1500).get("ok"):
            self.inbox.put(text)

    def speak_later(self, w):
        def run():
            ans = w.wait(240)
            w.later = False
            self.deliver_later(ans or self.ph["too_long"])
        w.later = True
        threading.Thread(target=run, daemon=True).start()

    def speak_when_voice_ready(self, text):
        def run():
            try:
                self.voice.warm()
            except Exception as err:
                log.warning("voice engine did not start: %s", err)
            self.deliver_later(text)
        self.voice.wake()
        threading.Thread(target=run, daemon=True).start()

    # ---- audio player
    def play(self, item, i=0, offset=0, behavior="REPLACE_ALL", previous=None, speech=None):
        token = json.dumps({"q": item["q"], "l": item["l"], "i": i, "n": item.get("n", 0) + 1}, separators=(",", ":"))
        stream = {"url": self.media.url(self.conf["public_url"], item["q"][i]), "token": token, "offsetInMilliseconds": offset}
        if behavior == "ENQUEUE":
            stream["expectedPreviousToken"] = previous
        r = {"directives": [{"type": "AudioPlayer.Play", "playBehavior": behavior, "audioItem": {"stream": stream}}]}
        if behavior != "ENQUEUE":
            r["shouldEndSession"] = True
            if speech:
                r["outputSpeech"] = {"type": "PlainText", "text": speech}
        return {"version": "1.0", "response": r}

    @staticmethod
    def step(item, d):
        i = item["i"] + d
        if 0 <= i < len(item["q"]):
            return i
        return i % len(item["q"]) if item["l"] else None

    def player(self, req, kind, intent):
        """AudioPlayer events and pause / resume / next / stop. None when the request is not about playback."""
        state = req.get("context", {}).get("AudioPlayer", {})
        token = req["request"].get("token") or state.get("token")
        try:
            item = json.loads(token)
        except (TypeError, ValueError):
            item = None
        if kind.startswith("AudioPlayer."):
            if kind == "AudioPlayer.PlaybackNearlyFinished" and item:
                i = self.step(item, 1)
                if i is not None:
                    return self.play(item, i, behavior="ENQUEUE", previous=token)
            if kind == "AudioPlayer.PlaybackFailed":
                log.warning("playback failed: %s", req["request"].get("error"))
            return EMPTY
        if kind.startswith("PlaybackController."):
            intent = {"Next": "AMAZON.NextIntent", "Previous": "AMAZON.PreviousIntent", "Play": "AMAZON.ResumeIntent",
                      "Pause": "AMAZON.PauseIntent"}.get(kind.split(".")[1].removesuffix("CommandIssued"), "")
        playing = state.get("playerActivity") in ("PLAYING", "PAUSED", "BUFFER_UNDERRUN") and item
        if intent == "AMAZON.PauseIntent" or intent in ("AMAZON.StopIntent", "AMAZON.CancelIntent") and playing:
            return STOP_AUDIO
        if item and intent == "AMAZON.ResumeIntent":
            return self.play(item, item["i"], state.get("offsetInMilliseconds", 0))
        if item and intent in ("AMAZON.NextIntent", "AMAZON.PreviousIntent", "AMAZON.StartOverIntent"):
            i = self.step(item, {"AMAZON.NextIntent": 1, "AMAZON.PreviousIntent": -1}.get(intent, 0))
            return self.play(item, i) if i is not None else STOP_AUDIO
        return EMPTY if kind.startswith("PlaybackController.") else None

    # ---- conversation
    def ask(self, text, sid):
        """Asks Claude. Returns (answer, deferred)."""
        w = self.chat.get(sid)
        if w.later or w.pending is not None:
            return self.ph["busy"], False
        log.info("heard: %s", text)
        self.chat.ask(w, text, sid)
        ans = w.wait(self.wait_s)
        if ans is None:
            self.speak_later(w)
            return None, True
        return ans, False

    def handle(self, req):
        r = req["request"]
        kind, intent = r["type"], r.get("intent", {}).get("name", "")
        sid = req.get("session", {}).get("sessionId", "none")
        log.info("request %s %s", kind, intent)
        out = self.player(req, kind, intent)
        if out is not None:
            return out
        if kind == "SessionEndedRequest":
            return EMPTY
        if kind not in ("LaunchRequest", "IntentRequest"):
            return response("Okay.", end=True)
        self.voice.wake()
        if kind == "LaunchRequest":
            self.chat.get(sid)
            try:
                return self.speak(self.ready.get_nowait(), may_defer=False)
            except queue.Empty:
                pass
            news = self.inbox.pop_all()
            text = self.ph["greeting"] + (f" {self.ph['while_away']} " + " ".join(news)[:900] if news else "")
            if news and not self.voice.can_speak_now(text):
                for n in news:  # do not wait for a slow engine at the greeting; keep the news for next time
                    self.inbox.put(n)
                text = self.ph["greeting"]
            return self.speak(text)
        if intent in ("AMAZON.StopIntent", "AMAZON.CancelIntent"):
            return self.speak(self.ph["bye"], end=True)
        if intent == "AMAZON.HelpIntent":
            return self.speak(self.ph["help"])
        text = (r.get("intent", {}).get("slots", {}).get("text", {}) or {}).get("value") or ""
        if not text:
            return self.speak(self.ph["didnt_catch"])
        item = self.media.find(text)
        if item:
            return self.play(item, speech=item["name"])
        ans, deferred = self.ask(text, sid)
        if deferred:
            return self.speak(self.ph["looking"], end=True)
        return self.speak(ans)

    # ---- tools for the voice conversation (called through tools_mcp.py)
    def remember(self, fact):
        with self.chat.persona.profile.open("a", encoding="utf-8") as f:
            f.write(f"- {datetime.now():%Y-%m-%d}: {' '.join(fact.split())[:400]}\n")
        return "Saved to memory."

    def play_on_echo(self, request):
        item = self.media.find(request, need_command=False)
        if not item:
            return "No such audio file. Use list_media."
        words = " ".join(w for w in normal(request).split() if w.isascii() and w.isalnum())
        self.notifier.command(f"ask {self.conf['invocation_name']} to play {words}", delay=6)
        return f"{item['name']} will start playing in a few seconds."

    def set_notifications(self, on):
        self.jobs.notify_sessions = bool(on)
        return "On." if on else "Off."

    def tool(self, name, a):
        turn = self.chat.turns
        return {
            "list_sessions": lambda: self.jobs.list_sessions(a.get("query", "")),
            "read_session": lambda: self.jobs.read_session(a["id"]),
            "prepare_job": lambda: self.jobs.prepare(turn, a["title"], a["task"], a.get("continue_id", "")),
            "start_job": lambda: self.jobs.start(turn),
            "stop_job": lambda: self.jobs.stop(a["id"]),
            "remember": lambda: self.remember(a["fact"]),
            "list_media": lambda: json.dumps([x["name"] for x in self.media.items()], ensure_ascii=False),
            "play": lambda: self.play_on_echo(a["request"]),
            "web_search": lambda: web_search(self.conf, a["question"]),
            "set_notifications": lambda: self.set_notifications(a["on"]),
        }[name]()


def make_handler(bridge):
    conf = bridge.conf

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, obj):
            data = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json;charset=UTF-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _media(self, head=False):
            f = bridge.media.file(self.path.split("?")[0])
            if not f:
                return self.send_error(404)
            size = f.stat().st_size
            start, end = 0, size - 1
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
            if m and (m[1] or m[2]):
                start = int(m[1]) if m[1] else max(0, size - int(m[2]))
                end = min(int(m[2]), size - 1) if m[1] and m[2] else size - 1
                if start > end:
                    return self.send_error(416)
            self.send_response(206 if m else 200)
            self.send_header("Content-Type", "audio/mpeg")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end - start + 1))
            if m:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            if head:
                return
            try:
                with f.open("rb") as fh:
                    fh.seek(start)
                    left = end - start + 1
                    while left > 0 and (chunk := fh.read(min(65536, left))):
                        self.wfile.write(chunk)
                        left -= len(chunk)
            except (ConnectionError, TimeoutError):
                pass  # the Echo moved on or stopped

        def do_HEAD(self):
            if self.path.startswith("/media/"):
                return self._media(head=True)
            self.send_response(200)
            self.end_headers()

        def do_GET(self):
            if self.path.startswith("/media/"):
                return self._media()
            if self.path.startswith("/audio/"):
                data = bridge.voice.get(self.path[len("/audio/"):].split("?")[0].removesuffix(".mp3"))
                self.send_response(200 if data else 404)
                self.send_header("Content-Type", "audio/mpeg")
                self.send_header("Content-Length", str(len(data or b"")))
                self.end_headers()
                if data:
                    self.wfile.write(data)
                return
            self._send(200, {"ok": True, "service": "alexa-claude-code"})

        def do_POST(self):
            body = self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 200_000))
            try:
                req = json.loads(body)
                alexa_verify.verify(self.headers, body, req, conf["skill_ids"], conf["verify_signature"])
            except Exception as e:
                log.warning("rejected: %s", e)
                return self._send(400, {"error": "bad request"})
            try:
                self._send(200, bridge.handle(req))
            except Exception:
                log.exception("handling failed")
                self._send(200, response("Oops, something went wrong on my side.", end=True))

    return Handler


def serve(conf):
    bridge = Bridge(conf)
    bridge.notifier.serve(bridge.tool)
    log.info("alexa-claude-code listening on 127.0.0.1:%s", conf["port"])
    ThreadingHTTPServer(("127.0.0.1", conf["port"]), make_handler(bridge)).serve_forever()
