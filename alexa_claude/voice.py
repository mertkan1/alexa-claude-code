"""Speaks answers with a voice of your choice, in any language.

Alexa's own voice only speaks the skill's language. With a local text-to-speech engine the bridge renders
the answer to MP3 and Alexa plays it with SSML <audio>, so the assistant can talk in Turkish, Polish, Hindi...

Engines (config "voice.engine"):
  alexa     Alexa's built-in voice. No audio files. Default.
  command   One process per sentence, e.g. Piper. "voice.command" is the argument list; {wav} is the output
            file and {text_file} a UTF-8 file with the text. With "voice.stdin": true the text goes to stdin.
  jsonl     A long-running process, for heavy GPU models that are slow to start. It prints a line containing
            {"ready": true}, then for each input line {"text": ..., "wav": ...} writes the WAV and prints
            {"ok": true} (or {"ok": false, "error": ...}).
  windows   A Windows voice (Settings > Time & language > Speech), chosen by "voice.windows_language" (e.g. tr-TR).
"""
import base64
import hashlib
import json
import logging
import os
import queue
import secrets
import subprocess
import tempfile
import threading
import time
import wave
from pathlib import Path

import lameenc
import numpy as np

from .config import NO_WINDOW, ROOT, path

log = logging.getLogger("bridge")
KEEP_SECONDS = 900
MAX_SECONDS = 235  # Alexa plays at most 240 seconds of audio per response


def normalize(pcm, rate, target_db=-13.0, ceiling=0.72):
    """Raises speech to about Alexa's own loudness. Silence is not measured; peaks are limited, not clipped."""
    x = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768
    n = max(1, rate // 50)
    if len(x) < n * 5:
        return pcm
    for _ in range(2):  # limiting the peaks lowers the level a little; the second pass makes up for it
        blocks = np.sqrt(np.mean(x[:len(x) // n * n].reshape(-1, n) ** 2, axis=1) + 1e-12)
        speech = blocks[blocks > blocks.max() * 0.1]
        x *= min(10 ** (target_db / 20) / float(np.sqrt(np.mean(speech ** 2))), 12.0)
        m = max(1, rate // 200)
        peak = np.abs(np.pad(x, (0, -len(x) % m))).reshape(-1, m).max(axis=1)
        peak = np.max(np.stack([np.roll(np.pad(peak, 3), k) for k in range(-3, 4)]), axis=0)[3:-3]
        gain = np.minimum(1.0, ceiling / np.maximum(peak, 1e-6))
        gain = np.convolve(np.pad(gain, 2, mode="edge"), np.ones(5) / 5, mode="valid")
        x *= np.interp(np.arange(len(x)), np.arange(len(gain)) * m + m / 2, gain)
    return (np.clip(x, -0.95, 0.95) * 32767).astype(np.int16).tobytes()


def read_wav(file, max_seconds=MAX_SECONDS):
    with wave.open(str(file), "rb") as w:
        if w.getsampwidth() != 2:
            raise RuntimeError("expected 16-bit WAV")
        rate = w.getframerate()
        return rate, w.getnchannels(), w.readframes(min(w.getnframes(), rate * max_seconds))


def temp_wav():
    return Path(tempfile.gettempdir()) / f"alexa-claude-{secrets.token_hex(8)}.wav"


class CommandEngine:
    """Starts the command for every sentence. Simple and stateless; fine for fast engines such as Piper."""

    name = "command"
    persistent = False

    def __init__(self, conf):
        self.cmd, self.stdin = conf["voice"]["command"], conf["voice"]["stdin"]
        if not self.cmd:
            raise ValueError('voice.engine "command" needs voice.command')

    def ready(self, wait=0.0):
        return True

    def synthesize(self, text, wav, timeout):
        tf = wav.with_suffix(".txt")
        tf.write_text(text, encoding="utf-8")
        try:
            args = [a.replace("{wav}", str(wav)).replace("{text_file}", str(tf)) for a in self.cmd]
            r = subprocess.run(args, input=text if self.stdin else None, capture_output=True, text=True,
                               encoding="utf-8", timeout=timeout, creationflags=NO_WINDOW)
            if r.returncode or not wav.exists():
                raise RuntimeError(f"voice command failed: {(r.stderr or r.stdout)[-300:]}")
        finally:
            tf.unlink(missing_ok=True)


class LineEngine:
    """A process kept open that answers one line per request."""

    name = "line"
    persistent = True

    def __init__(self, conf):
        self.start_timeout = conf["voice"]["start_timeout"]
        self.lock = threading.Lock()
        self.proc = None
        self.lines = None
        self.is_open = False  # readable without the lock

    def command(self):
        raise NotImplementedError

    def popen_args(self):
        return {}

    def request(self, text, wav):
        raise NotImplementedError

    def check(self, line):
        raise NotImplementedError

    def is_ready_line(self, line):
        raise NotImplementedError

    def _ensure(self):
        if self.proc is not None and self.proc.poll() is None:
            return
        self.proc = subprocess.Popen(
            self.command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
            encoding="utf-8", errors="replace", bufsize=1, creationflags=NO_WINDOW, **self.popen_args())
        self.lines = queue.Queue()
        threading.Thread(target=self._pump, args=(self.proc, self.lines), daemon=True).start()
        try:
            while True:
                line = self.lines.get(timeout=self.start_timeout)
                if line is None:
                    raise RuntimeError(f"{self.name} did not start")
                if self.is_ready_line(line):
                    self.is_open = True
                    return
        except queue.Empty:
            self.stop()
            raise RuntimeError(f"{self.name} start timed out") from None

    @staticmethod
    def _pump(proc, lines):
        for line in proc.stdout:
            lines.put(line.strip())
        lines.put(None)

    def stop(self):
        self.is_open = False
        if self.proc is not None:
            self.proc.kill()
            self.proc = None

    def warm(self):
        with self.lock:
            self._ensure()

    def ready(self, wait=0.0):
        """Open and idle? Waits at most `wait` seconds while it is busy or starting."""
        if not self.lock.acquire(timeout=wait):
            return False
        try:
            return self.proc is not None and self.proc.poll() is None
        finally:
            self.lock.release()

    def synthesize(self, text, wav, timeout):
        with self.lock:
            self._ensure()
            self.proc.stdin.write(self.request(text, str(wav)) + "\n")
            self.proc.stdin.flush()
            try:
                line = self.lines.get(timeout=timeout)
            except queue.Empty:
                self.stop()
                raise RuntimeError(f"{self.name} timed out") from None
            self.check(line)


class JsonlEngine(LineEngine):
    name = "jsonl"

    def __init__(self, conf):
        super().__init__(conf)
        self.cmd, self.cwd = conf["voice"]["jsonl_command"], conf["voice"]["jsonl_cwd"]
        if not self.cmd:
            raise ValueError('voice.engine "jsonl" needs voice.jsonl_command')

    def command(self):
        return self.cmd

    def popen_args(self):
        return {"cwd": str(path(self.cwd)) if self.cwd else None, "env": {**os.environ, "PYTHONUTF8": "1"}}

    def is_ready_line(self, line):
        try:
            return bool(json.loads(line).get("ready"))
        except (ValueError, AttributeError):
            return False

    def request(self, text, wav):
        return json.dumps({"text": " ".join(text.split()), "wav": wav}, ensure_ascii=False)

    def check(self, line):
        try:
            ok = bool(line) and json.loads(line).get("ok")
        except ValueError:
            ok = False
        if not ok:
            raise RuntimeError(f"jsonl voice error: {line}")


class WindowsEngine(LineEngine):
    name = "windows"

    def __init__(self, conf):
        super().__init__(conf)
        self.language = conf["voice"]["windows_language"]

    def command(self):
        return ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                str(ROOT / "scripts" / "windows_tts.ps1"), self.language]

    def is_ready_line(self, line):
        if line.startswith("NOVOICE"):
            raise RuntimeError(f"no Windows voice for {self.language!r}")
        return line.startswith("READY")

    def request(self, text, wav):
        return base64.b64encode(text.encode()).decode() + "|" + wav

    def check(self, line):
        if line != "OK":
            raise RuntimeError(f"Windows voice error: {line}")


ENGINES = {"command": CommandEngine, "jsonl": JsonlEngine, "windows": WindowsEngine}


class Voice:
    def __init__(self, conf):
        name = conf["voice"]["engine"]
        self.local = name != "alexa"
        self.engine = ENGINES[name](conf) if self.local else None
        self.cache = conf["state"] / "phrase_cache"
        self.idle = conf["voice"]["idle_unload_minutes"] * 60
        self.clips = {}  # random name -> (mp3, expiry)
        self.last_used = time.time()
        if self.local and self.engine.persistent:
            threading.Thread(target=self._unload_idle, daemon=True).start()

    # ---- fixed phrases are rendered once and kept on disk, so they play even while a slow engine starts
    def _key(self, text):
        return hashlib.sha1(" ".join(text.split()).encode("utf-8")).hexdigest()[:16]

    def cached(self, text):
        p = self.cache / f"{self._key(text)}.wav"
        return read_wav(p) if p.exists() else None

    def precache(self, phrases):
        if self.local:
            threading.Thread(target=self._precache, args=(list(phrases),), daemon=True).start()

    def _precache(self, phrases):
        missing = [t for t in phrases if not self.cached(t)]
        try:
            for t in missing:
                rate, ch, pcm = self._render(t, timeout=60)
                self.cache.mkdir(parents=True, exist_ok=True)
                with wave.open(str(self.cache / f"{self._key(t)}.wav"), "wb") as w:
                    w.setnchannels(ch)
                    w.setsampwidth(2)
                    w.setframerate(rate)
                    w.writeframes(pcm)
            if missing:
                log.info("cached %d fixed phrases", len(missing))
        except Exception as err:
            log.warning("could not cache fixed phrases: %s", err)

    # ---- engine life cycle
    def can_speak_now(self, text):
        return not self.local or not self.engine.persistent or self.engine.is_open or self.cached(text) is not None

    def wake(self):
        """Someone started talking: start a slow engine in the background."""
        self.last_used = time.time()
        if self.local and self.engine.persistent and not self.engine.lock.locked() and not self.engine.ready():
            threading.Thread(target=self.warm, daemon=True).start()

    def warm(self):
        if self.local and self.engine.persistent:
            self.engine.warm()

    def _unload_idle(self):
        """Large models use a lot of memory; close the engine when nobody has talked for a while."""
        while True:
            time.sleep(30)
            if time.time() - self.last_used > self.idle and self.engine.ready():
                with self.engine.lock:
                    self.engine.stop()
                log.info("voice engine idle, closed")

    # ---- rendering
    def _render(self, text, timeout):
        wav = temp_wav()
        try:
            self.engine.synthesize(text, wav, timeout)
            return read_wav(wav)
        finally:
            wav.unlink(missing_ok=True)

    def mp3(self, text):
        self.last_used = time.time()
        rate, ch, pcm = self.cached(text) or self._render(text, timeout=30)
        pcm = normalize(pcm, rate * ch)
        enc = lameenc.Encoder()
        enc.set_bit_rate(48)  # Alexa SSML audio: MP3, 48 kbps, 16/22.05/24 kHz
        enc.set_in_sample_rate(rate)
        enc.set_out_sample_rate(24000)
        enc.set_channels(ch)
        enc.set_quality(5)
        enc.silence()
        return bytes(enc.encode(pcm)) + bytes(enc.flush())

    def publish(self, text):
        """Keeps the MP3 in memory for 15 minutes under an unguessable name and returns the name."""
        data, now = self.mp3(text), time.time()
        name = secrets.token_urlsafe(24)
        self.clips = {k: v for k, v in self.clips.items() if v[1] > now}
        self.clips[name] = (data, now + KEEP_SECONDS)
        return name

    def get(self, name):
        item = self.clips.get(name)
        return item[0] if item and item[1] > time.time() else None
