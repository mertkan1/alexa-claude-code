"""Hands work to Claude Code and tells you, out loud, when it is done.

A job is a full Claude Code session (`claude -p`) started in the background with YOUR normal setup: your
CLAUDE.md, skills, plugins and MCP servers. The voice assistant only drafts the task; the job starts after
you confirm it in a later sentence. When the process ends, its last "SPOKEN:" line is read on the Echo.

This module also lists and reads the Claude Code sessions on this computer (from ~/.claude/projects), and
announces long sessions of your own when they finish.
"""
import json
import logging
import os
import re
import signal
import subprocess
import threading
import time
import uuid
from pathlib import Path

from .config import NO_WINDOW, ROOT, model_args, path

log = logging.getLogger("bridge")
WINDOWS = os.name == "nt"


def load(p, default):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def save(p, data):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


def clean_env():
    """Jobs run with your normal Claude Code settings, not with the bridge's or another session's variables."""
    return {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTHROPIC"))} | {"PYTHONUTF8": "1"}


def pid_alive(pid):
    if WINDOWS:
        r = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"], capture_output=True, text=True,
                           errors="replace", creationflags=NO_WINDOW)
        return f'"{pid}"' in r.stdout
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def kill_tree(pid):
    if WINDOWS:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=NO_WINDOW)
    else:
        try:
            os.killpg(pid, signal.SIGTERM)
        except OSError:
            pass


def spoken_line(text):
    lines = [x.strip().strip("*") for x in text.splitlines() if x.strip().strip("*").upper().startswith("SPOKEN:")]
    return lines[-1][len("SPOKEN:"):].strip(" *")[:400] if lines else ""


def project_folder(directory):
    """Claude Code stores the transcripts of a folder under projects/<folder path with symbols as dashes>."""
    return re.sub(r"[^A-Za-z0-9]", "-", str(directory))


class Inbox:
    """Announcements that could not be spoken (quiet hours, Echo offline). Read out at the next greeting."""

    def __init__(self, conf):
        self.file = conf["state"] / "inbox.json"

    def put(self, text):
        box = load(self.file, [])
        if text not in box:
            save(self.file, (box + [text])[-8:])

    def pop_all(self):
        box = load(self.file, [])
        if box:
            save(self.file, [])
        return box


class Sessions:
    """Read-only view of the Claude Code transcripts on this computer."""

    def __init__(self, conf, skip_dirs=()):
        self.root = path(conf["claude_projects_dir"])
        self.skip = {project_folder(d) for d in skip_dirs}

    def files(self, since):
        out = []
        for d in self.root.glob("*"):
            if d.name in self.skip or not d.is_dir():
                continue
            for f in d.glob("*.jsonl"):
                try:
                    m = f.stat().st_mtime
                except OSError:
                    continue
                if m > since:
                    out.append((m, f))
        return [f for _, f in sorted(out, reverse=True)]

    @staticmethod
    def _chunks(f, head=200_000, tail=1_500_000):
        size = f.stat().st_size
        with f.open("rb") as h:
            first = h.read(head)
            h.seek(max(0, size - tail))  # may overlap the head on small files; both are read-only views
            last = h.read()
        return first.decode("utf-8", "replace").splitlines(), last.decode("utf-8", "replace").splitlines()

    @staticmethod
    def _messages(lines):
        for s in lines:
            try:
                d = json.loads(s)
            except ValueError:
                continue
            if d.get("type") not in ("user", "assistant") or d.get("isSidechain") or d.get("isMeta"):
                continue
            c = d.get("message", {}).get("content")
            text = c if isinstance(c, str) else " ".join(b.get("text", "") for b in c or [] if b.get("type") == "text")
            if text.strip() and not text.lstrip().startswith("<"):
                yield d["type"], text.strip(), d

    def title(self, f, head, tail):
        for s in reversed(head + tail):
            if '"custom-title"' in s or '"ai-title"' in s or '"summary"' in s:
                try:
                    d = json.loads(s)
                except ValueError:
                    continue
                t = d.get("customTitle") or d.get("aiTitle") or (d.get("summary") if d.get("type") == "summary" else "")
                if t:
                    return t
        first = next((t for kind, t, _ in self._messages(head) if kind == "user"), "")
        return " ".join(first.split()[:10]) or f.stem[:8]

    def describe(self, f):
        head, tail = self._chunks(f)
        msgs = list(self._messages(tail))
        last = msgs[-1] if msgs else None
        idle = time.time() - f.stat().st_mtime
        status = "working" if idle < 60 else "waiting for you" if last and last[0] == "assistant" else "idle"
        return {"id": f.stem, "title": self.title(f, head, tail), "status": status,
                "last_activity": time.strftime("%d %b %H:%M", time.localtime(f.stat().st_mtime)),
                "last_message": (last[1][:300] if last else "")}

    def finished_turn(self, f):
        """True when the last record is the assistant ending its turn."""
        _, tail = self._chunks(f, head=0, tail=200_000)
        for s in reversed(tail):
            try:
                d = json.loads(s)
            except ValueError:
                continue
            if d.get("type") == "assistant":
                return d.get("message", {}).get("stop_reason") in ("end_turn", None)
            if d.get("type") == "user":
                return False
        return False

    def read(self, session_id):
        f = next(self.root.glob(f"*/{session_id}.jsonl"), None) if re.fullmatch(r"[0-9a-f-]{36}", session_id) else None
        if not f:
            return "No transcript found for that session."
        _, tail = self._chunks(f, head=0)
        msgs = [("Owner: " if k == "user" else "Claude: ") + t[:1800] for k, t, _ in self._messages(tail)]
        return "\n\n".join(msgs[-6:]) or "No messages to read."


class Jobs:
    def __init__(self, conf, announce):
        self.conf, self.jc, self.announce = conf, conf["jobs"], announce
        self.file = conf["state"] / "jobs.json"
        self.out_dir = conf["state"] / "jobs"
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.jobs = load(self.file, [])
        self.procs = {}
        self.draft = None
        self.notify_sessions = conf["watch_sessions"]["enabled"]
        self.sessions = Sessions(conf, skip_dirs=[conf["state"] / "chat"])
        self.rules = (ROOT / "prompts" / "job_rules.md").read_text(encoding="utf-8")
        threading.Thread(target=self._watch, daemon=True).start()

    # ---- drafting and starting: the owner must confirm in a later sentence
    def prepare(self, turn, title, task, continue_id=""):
        previous = None
        if continue_id:
            previous = next((x for x in self.jobs if x["id"] == continue_id), None)
            if not previous:
                return "There is no voice job with that id. Prepare a new job instead."
            if previous["status"] == "running":
                return "That job is still running. Wait until it ends."
        self.draft = {"turn": turn, "title": title.strip()[:80], "task": task.strip(), "continue": previous}
        return "Draft ready, NOT started. Say the job in one sentence and ask whether to start it. Call start_job only after a yes."

    def start(self, turn):
        with self.lock:
            d = self.draft
            if not d:
                return "There is no draft. Call prepare_job first."
            if d["turn"] == turn:
                return "Not started: the owner has not confirmed yet. Ask, and wait for the answer."
            if sum(x["status"] == "running" for x in self.jobs) >= self.jc["max_parallel"]:
                return f"Not started: {self.jc['max_parallel']} jobs are already running."
            self.draft = None
            prev = d["continue"]
            sid = prev["session"] if prev else str(uuid.uuid4())
            jid = uuid.uuid4().hex[:6]
            cmd = [*self.conf["claude_cmd"], "-p", *model_args(self.jc), "--permission-mode", self.jc["permission_mode"],
                   "--permission-prompts", "none", "--output-format", "json", "--name", "Voice: " + d["title"],
                   "--append-system-prompt", self.rules, "--resume" if prev else "--session-id", sid,
                   *self.jc["extra_args"]]
            if self.jc["disallowed_tools"]:
                cmd += ["--disallowedTools", *self.jc["disallowed_tools"]]
            out = self.out_dir / f"{jid}.json"
            with out.open("w", encoding="utf-8") as o, out.with_suffix(".err").open("w", encoding="utf-8") as e:
                p = subprocess.Popen(cmd, cwd=path(self.jc["workdir"]), env=clean_env(), stdin=subprocess.PIPE,
                                     stdout=o, stderr=e, text=True, encoding="utf-8", creationflags=NO_WINDOW,
                                     start_new_session=not WINDOWS)
            p.stdin.write(d["task"])
            p.stdin.close()
            self.procs[jid] = p
            self.jobs.append({"id": jid, "title": d["title"], "task": d["task"], "session": sid, "pid": p.pid,
                              "status": "running", "started": time.time(), "ended": None, "result": ""})
            self.jobs = self.jobs[-60:]
            save(self.file, self.jobs)
            log.info("job %s started: %s", jid, d["title"])
            return f"Started, id {jid}. You will hear when it is done."

    def _running(self, x):
        p = self.procs.get(x["id"])
        return p.poll() is None if p else pid_alive(x["pid"])

    def stop(self, jid):
        with self.lock:
            x = next((x for x in self.jobs if x["id"] == jid and x["status"] == "running"), None)
            if not x:
                return "No running job with that id."
            if self._running(x):
                kill_tree(x["pid"])
            x.update(status="stopped", ended=time.time())
            save(self.file, self.jobs)
            return "Stopped."

    def _check_jobs(self):
        ph = self.conf["phrases"]
        for x in [x for x in self.jobs if x["status"] == "running"]:
            if self._running(x):
                if time.time() - x["started"] > self.jc["max_hours"] * 3600:
                    self.stop(x["id"])
                    self.announce(ph["job_timeout"].format(title=x["title"], hours=self.jc["max_hours"]))
                continue
            with self.lock:
                if x["status"] != "running":
                    continue
                out = load(self.out_dir / f"{x['id']}.json", {})
                text = out.get("result") or ""
                ok = bool(text) and not out.get("is_error")
                x.update(status="done" if ok else "failed", ended=time.time(), result=text[-4000:])
                self.procs.pop(x["id"], None)
                save(self.file, self.jobs)
            log.info("job %s: %s", x["status"], x["title"])
            self.announce(f"{ph['job_done'].format(title=x['title'])} {spoken_line(text)}".strip() if ok
                          else ph["job_failed"].format(title=x["title"]))

    # ---- sessions on this computer
    def list_sessions(self, query=""):
        days = 30 if query else 4
        rows = [{"id": x["id"], "title": x["title"], "kind": "voice job", "status": x["status"],
                 "last_activity": time.strftime("%d %b %H:%M", time.localtime(x["ended"] or x["started"]))}
                for x in reversed(self.jobs[-12:])]
        job_sessions = {x["session"] for x in self.jobs}
        for f in self.sessions.files(time.time() - days * 86400)[:40]:
            if f.stem not in job_sessions:
                rows.append({**self.sessions.describe(f), "kind": "Claude Code session"})
        if query:
            words = query.casefold().split()
            rows = [r for r in rows if any(w in json.dumps(r, ensure_ascii=False).casefold() for w in words)]
        return json.dumps(rows[:15], ensure_ascii=False)

    def read_session(self, sid):
        x = next((x for x in self.jobs if x["id"] == sid), None)
        if x and x["result"]:
            return x["result"]
        return self.sessions.read(x["session"] if x else sid)

    def _watch(self):
        """Every 10 s: finished jobs, and your own long sessions that just went quiet after their answer."""
        busy_since, announced = {}, {}
        min_busy = self.conf["watch_sessions"]["min_minutes"] * 60
        while True:
            time.sleep(10)
            try:
                self._check_jobs()
                if not self.notify_sessions:
                    continue
                now = time.time()
                job_sessions = {x["session"] for x in self.jobs}
                for f in self.sessions.files(now - 3600):
                    m = f.stat().st_mtime
                    if f.stem in job_sessions:
                        continue
                    if now - m < 45:  # still writing
                        busy_since.setdefault(f, now)
                        continue
                    start = busy_since.pop(f, None)
                    if start is None or announced.get(f) == m or m - start < min_busy:
                        continue
                    announced[f] = m
                    if self.sessions.finished_turn(f):
                        head, tail = self.sessions._chunks(f)
                        self.announce(self.conf["phrases"]["session_done"].format(title=self.sessions.title(f, head, tail)))
            except Exception:
                log.exception("watcher")
