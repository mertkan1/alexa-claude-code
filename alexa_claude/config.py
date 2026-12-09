"""Loads config.json and fills in defaults. Every path may use ~ and environment variables."""
import json
import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

DEFAULTS = {
    "assistant_name": "Claude",
    "owner_name": "",
    "language": "English",
    "invocation_name": "home agent",
    "skill_ids": [],
    "public_url": "",
    "port": 8795,
    "tools_port": 8796,
    "claude": "claude",
    "isolated_chat_config": True,
    "claude_projects_dir": "~/.claude/projects",
    "state_dir": "state",
    "media_dir": "media",
    "answer_wait_seconds": 6.0,
    "day_start_hour": 4,
    "quiet_hours": [22, 8],
    "verify_signature": True,
    "readable_dirs": [],
    "chat": {"model": "opus", "effort": "medium"},
    "search": {"model": "sonnet", "effort": "low", "default_location": ""},
    "jobs": {
        "model": "opus",
        "effort": "medium",
        "workdir": "~",
        "max_parallel": 3,
        "max_hours": 3,
        "permission_mode": "auto",
        "extra_args": [],
        "disallowed_tools": [
            "mcp__*__send_email", "mcp__*__send_message", "mcp__*__reply", "mcp__*__forward",
            "mcp__*__share_file", "mcp__*__place_*", "mcp__*__buy_*", "mcp__*__create_order*",
        ],
    },
    "watch_sessions": {"enabled": True, "min_minutes": 5},
    "voice": {
        "engine": "alexa",
        "command": [],
        "stdin": True,
        "jsonl_command": [],
        "jsonl_cwd": "",
        "windows_language": "",
        "start_timeout": 90,
        "idle_unload_minutes": 10,
    },
    "echo": {
        "device": "",
        "amazon_page": "amazon.com",
        "alexa_service_host": "pitangui.amazon.com",
        "accept_language": "en-US",
        "proxy_language": "en_US",
    },
    "phrases": {
        "greeting": "Hi{owner}. What can I do?",
        "while_away": "While you were away:",
        "looking": "Let me look into that. I'll tell you when it's ready.",
        "busy": "I'm still working on your last question. I'll tell you shortly.",
        "warming": "One moment, my voice is starting up. I'll answer when it's ready.",
        "bye": "Bye.",
        "help": "You can ask about your Claude sessions, start a new job on the computer, play something, or just talk.",
        "didnt_catch": "Sorry, I didn't catch that. Can you say it again?",
        "reprompt": "Anything else?",
        "error": "I can't reach Claude right now. Please check the computer.",
        "too_long": "That took too long, I couldn't get an answer.",
        "lost": "Sorry, I lost my train of thought. Can you ask again?",
        "job_done": "{title} is done.",
        "job_failed": "{title} didn't finish, there was an error.",
        "job_timeout": "{title} ran for more than {hours} hours, so I stopped it.",
        "session_done": "Your session {title} has finished.",
        "voice_broken": "Sorry, my voice is not working right now.",
    },
}


def _merge(base, over):
    out = dict(base)
    for k, v in over.items():
        out[k] = _merge(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
    return out


def path(p, root=ROOT):
    p = Path(os.path.expandvars(os.path.expanduser(str(p))))
    return p if p.is_absolute() else root / p


def load(file=None):
    file = Path(file or os.environ.get("ALEXA_CLAUDE_CONFIG") or ROOT / "config.json")
    conf = _merge(DEFAULTS, json.loads(file.read_text(encoding="utf-8")))
    claude = conf["claude"]
    if isinstance(claude, str):
        claude = [shutil.which(claude) or claude]
    conf["claude_cmd"] = [str(c) for c in claude]
    conf["state"] = path(conf["state_dir"])
    conf["state"].mkdir(parents=True, exist_ok=True)
    conf["media"] = path(conf["media_dir"])
    conf["public_url"] = conf["public_url"].rstrip("/")
    owner = conf["owner_name"].strip()
    conf["phrases"]["greeting"] = conf["phrases"]["greeting"].replace("{owner}", f" {owner}" if owner else "")
    return conf


def model_args(section):
    out = []
    if section.get("model"):
        out += ["--model", section["model"]]
    if section.get("effort"):
        out += ["--effort", section["effort"]]
    return out


# Keeps helper processes from flashing console windows on Windows; 0 elsewhere.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
