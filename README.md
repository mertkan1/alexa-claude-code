# alexa-claude-code

Talk to **Claude Code** through an **Amazon Echo**, and hand it work by voice.

<p align="center"><img src="docs/poster.png" alt="Owner's manual poster: talk, delegate, hear back, check in" width="540"></p>

> "Alexa, open home agent." — "Hi. What can I do?"
> "What are my sessions doing?" — "Two are idle. The website refactor finished and is waiting for you."
> "Start a job: turn last week's meeting notes into a summary." — "I'll summarize last week's notes into one page. Shall I start?"
> "Yes." — "Started. You'll hear when it's done."
> *…twenty minutes later, without being asked, the Echo says:* "Meeting summary is done. It's in your notes folder."

This is a small bridge that runs on your own computer. Your Echo becomes a voice front end for the Claude Code you already use: same login, same subscription, no API key needed, and jobs started by voice run with your full Claude Code setup (CLAUDE.md, skills, plugins, MCP servers).

## What it does

- **Conversation.** Everything you say after "open home agent" goes to Claude and the answer is spoken. One conversation lasts the whole day and survives restarts; at night it is summarized into a few notes that the next day starts with.
- **Delegation.** "Start a job…" drafts a task; after you say yes, a full Claude Code session starts in the background. When it ends, the Echo tells you the result in one or two sentences.
- **Your sessions.** Ask what your Claude Code sessions are doing, which one is waiting for you, or what the last one said. Optionally the Echo announces when a long session of yours finishes ("Your session *database migration* has finished").
- **Answers that take longer than Alexa allows.** Alexa waits about 8 seconds. When Claude needs longer, the Echo says "let me look into that", and when the answer is ready the bridge opens the skill again and speaks it, with the microphone open for your reply.
- **Any language out loud.** Alexa's recognition needs one of its supported languages, but the answer can be spoken by a local text-to-speech engine (Piper, a Windows voice, or your own GPU model), so you can talk in English and hear answers in Turkish, Polish, Hindi…
- **Announcements from anywhere.** `python scripts/announce.py "The render is done"` makes the Echo say it, from any script or scheduled task.
- **Your audio.** Put MP3s in `media/` and say "play birthday song". Files in `media/loop/` repeat (white noise, rain).
- **Web search, memory.** Weather and news through an isolated web search; "remember that…" adds a lasting fact.

## How it works

```mermaid
flowchart LR
    You((You)) -- speech --> Echo
    Echo -- request --> Amazon[Alexa cloud]
    Amazon -- HTTPS, signed --> Tunnel[Public HTTPS<br/>Tailscale Funnel / Cloudflare Tunnel]
    Tunnel --> Bridge[Bridge<br/>python -m alexa_claude]
    Bridge -- stream-json --> Chat[claude -p<br/>warm, one per day]
    Chat -- MCP tools --> Bridge
    Bridge -- "claude -p (background)" --> Jobs[Job sessions<br/>your full setup]
    Bridge -- reads --> Transcripts[~/.claude/projects]
    Bridge -- echo.js --> Echo
```

- **Warm process.** A cold `claude -p` takes seconds to start, and Alexa's 8 seconds are short. The bridge keeps one `claude -p --input-format stream-json` process open and writes each sentence to it, so only the model's thinking time counts.
- **Lean chat, full jobs.** The voice chat runs with a separate Claude Code config folder: it does not load your personal CLAUDE.md, plugins or MCP servers, starts fast, and has only the tools the bridge gives it (read-only file access to folders you choose, plus the bridge tools). Jobs run with your normal environment, so they can do everything your Claude Code can.
- **Talking first.** A skill cannot start talking on its own. To announce a finished job, the bridge uses [alexa-remote2](https://github.com/Apollon77/alexa-remote) to send your Echo a "speak" or a voice command, the same way the Alexa app does.
- **Safety by design.** Requests are checked with Amazon's signature scheme; a job never starts in the same sentence it was drafted; jobs are told not to buy, send, publish or delete; and `echo.js` accepts only an allowlist of commands. See [Security](#security).

## Requirements

- An Amazon Echo (any model) and an Amazon developer account (free).
- [Claude Code](https://docs.claude.com/en/docs/claude-code) installed and logged in on the computer that runs the bridge.
- Python 3.11+ and Node.js 18+.
- A way to reach the bridge over public HTTPS with a trusted certificate, such as [Tailscale Funnel](https://tailscale.com/kb/1223/funnel) or [Cloudflare Tunnel](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/). No port forwarding needed.
- The computer must be on when you want to talk to it.

Developed on Windows 11, where the setup it grew out of is in daily use. The code is plain Python and Node and should run on macOS and Linux, but that has not been tested yet; the `windows` voice engine is Windows only.

## Setup

### 1. Get the code

```bash
git clone https://github.com/<you>/alexa-claude-code
cd alexa-claude-code
pip install -r requirements.txt
cd echo && npm install && cd ..
cp config.example.json config.json
```

### 2. Make the bridge reachable

The bridge listens on `127.0.0.1:8795`. With Tailscale:

```bash
tailscale funnel --bg 8795
```

Your endpoint is then `https://<machine>.<tailnet>.ts.net/alexa`. Put the part before `/alexa` in `config.json` as `public_url`. Only port 8795 is exposed; the tools port (8796) stays local.

### 3. Create the Alexa skill

In the [Alexa developer console](https://developer.amazon.com/alexa/console/ask):

1. **Create Skill** → name it, choose the language of your Echo (for example English (US)), model **Custom**, hosting **Provision your own**, template **Start from scratch**.
2. **Interaction Model → JSON Editor**: paste `skill-package/interactionModels/custom/en-US.json`. Change `invocationName` if you like (and `invocation_name` in `config.json` to match). **Save**, then **Build**.
3. **Interfaces**: turn on **Audio Player**, save, build again.
4. **Endpoint**: HTTPS, default region `https://<your public_url>/alexa`, certificate option *"My development endpoint has a certificate from a trusted certificate authority"*.
5. **Test** tab: set testing to **Development**. The skill now works on every Echo on your account. It never needs to be published.
6. Copy the skill ID (`amzn1.ask.skill…`) into `skill_ids` in `config.json`.

If your Echo's language is not English (US), add that locale in the console and paste the same interaction model; Alexa routes by the device language.

The `skill-package/` folder also works with [ask-cli](https://developer.amazon.com/en-US/docs/alexa/smapi/quick-start-alexa-skills-kit-command-line-interface.html) if you prefer deploying from the command line.

### 4. Log in for the voice chat

The chat uses its own config folder (`state/claude-config`), so it needs its own login once. The simplest way is a long-lived token from your subscription:

```bash
claude setup-token
```

Save the printed token (it starts with `sk-ant-oat`) in `state/oauth_token`. Alternatively set `"isolated_chat_config": false` to use your normal login, at the cost of a slower start and your personal CLAUDE.md being loaded into the voice chat.

### 5. Let the bridge speak first (optional but recommended)

Announcements and late answers need the bridge to reach your Echo:

```bash
node echo/echo.js login     # open http://localhost:3457 on this computer and log in to Amazon
node echo/echo.js devices   # pick your Echo's name
```

Put the name in `config.json` as `echo.device`, then `node echo/echo.js check`. Outside the US, set `echo.amazon_page` and `echo.alexa_service_host` for your region (for example `amazon.de` and `layla.amazon.de`); the alexa-remote2 documentation lists the others.

### 6. Run it

```bash
python -m alexa_claude
```

Say "Alexa, open home agent". To start it with the computer, create a scheduled task (Windows Task Scheduler, "At startup", run whether the user is logged on or not), a `systemd` user service, or a `launchd` agent that runs the same command in this folder.

## Choosing a voice

`voice.engine` in `config.json`:

| engine | what speaks | notes |
|---|---|---|
| `alexa` | Alexa's own voice | Default. Speaks the skill's language. |
| `command` | Any CLI that writes a WAV | Started once per answer. Example with [Piper](https://github.com/rhasspy/piper): `"command": ["piper", "--model", "/voices/tr_TR-dfki-medium.onnx", "--output_file", "{wav}"]` (text goes to stdin; `{text_file}` is also available). |
| `jsonl` | A long-running process | For large GPU models that are slow to start. It prints a line with `{"ready": true}`, then for each line `{"text": …, "wav": …}` writes the WAV and prints `{"ok": true}`. Closed after `idle_unload_minutes`; while it starts, cached phrases cover the wait. |
| `windows` | An installed Windows voice | `"windows_language": "tr-TR"`. Add voices in Settings → Time & language → Speech. |

With a local engine, set `language` (the language the assistant answers in) and translate `phrases` in `config.json` into that language. The bridge normalizes loudness to match Alexa and encodes MP3 the way Alexa requires.

## Configuration

Everything has a default except `skill_ids` and `public_url`. The main keys:

| key | default | meaning |
|---|---|---|
| `assistant_name`, `owner_name` | `Claude`, empty | How the assistant calls itself and you. |
| `language` | `English` | Language of the answers. |
| `invocation_name` | `home agent` | Must match the skill's invocation name. |
| `readable_dirs` | `[]` | Folders the voice chat may read (never write). |
| `chat`, `search`, `jobs` | opus / sonnet / opus | `model` and `effort` for each kind of call. |
| `jobs.workdir` | `~` | Folder where jobs start. |
| `jobs.permission_mode` | `auto` | Claude Code permission mode for jobs. |
| `jobs.disallowed_tools` | messaging, buying, ordering | Tools a job never gets, as Claude Code permission rules. Add your own MCP tools that send or spend. |
| `jobs.max_parallel`, `jobs.max_hours` | 3, 3 | Limits; a job running longer is stopped. |
| `watch_sessions` | on, 5 min | Announce your own sessions that finish after working at least this long. |
| `quiet_hours` | `[22, 8]` | No announcements in this window; they are read at your next "open". |
| `answer_wait_seconds` | 6 | How long to wait before switching to "I'll tell you when it's ready". |
| `day_start_hour` | 4 | When a new day's conversation starts. |
| `phrases` | English | Fixed sentences the bridge says itself. |
| `prompts/*.md` | | The assistant's instructions, the rules every job gets, the nightly notes prompt. Edit freely. |

State (conversation ids, memory, notes, job results, logs, tokens) lives in `state/`, which is git-ignored.

## Security

Read this before you run it. The bridge connects a microphone in your home to an agent that can work on your computer.

- **Who can reach it.** Only port 8795 is public. Every request must carry a valid Amazon signature for one of your `skill_ids` and be less than 150 seconds old. Audio and media URLs are random or HMAC-signed. The tools port (8796) listens on localhost only, checks the Host header (against DNS rebinding) and requires a secret that is new on every start, so neither a web page in your browser nor another user on the computer can call it.
- **Who can talk to it.** Anyone near your Echo, or anyone with access to your Amazon account, can talk to the skill. Alexa voice profiles are not checked. The prompt tells the assistant not to read out passwords, balances or health information; do not rely on that alone for secrets.
- **What the voice chat can do.** Read files in `readable_dirs` (with common secret patterns blocked), list and read your Claude Code transcripts, search the web, and draft jobs. It cannot write files or run commands.
- **What a job can do.** A job is a Claude Code session in the permission mode you choose (`auto` by default) with your normal tools. Safeguards: it starts only after a confirmation in a later sentence; it gets rules forbidding purchases, messages, publishing and permanent deletion; tools in `jobs.disallowed_tools` are removed; at most `max_parallel` run, each for at most `max_hours`. Treat jobs as you would treat Claude Code running unattended, and keep the disallowed list up to date with your MCP servers.
- **Prompt injection.** Web search runs in a separate call that has only the WebSearch tool; its answer reaches the chat as text. Jobs read whatever the task leads them to, like any Claude Code session.
- **Amazon login.** `echo.js` uses alexa-remote2, an unofficial library that logs in with your Amazon cookie. The cookie is stored in `echo/auth/` and used only to make the configured Echo speak or run `stop`, `open <your skill>` and `ask <your skill> to play …`. If you prefer not to do this, skip step 5: everything except announcements and late answers still works.

## Limitations

- Alexa recognizes speech only in its supported languages, and a catch-all slot is not perfect: names and unusual words get garbled. The prompt asks Claude to guess the closest session or project name.
- The skill is "open home agent" first, then talk. Alexa does not let a custom skill own the wake word.
- alexa-remote2 is unofficial; Amazon may change its private API. Announcements stop working until the library catches up; the rest keeps working.
- One conversation for the whole household. Several Echos work, but announcements go to the one in `echo.device`.

## Adding your own tool

1. Add the tool's name, description and parameters to `TOOLS` in `alexa_claude/tools_mcp.py`.
2. Add a line for it in `Bridge.tool()` in `alexa_claude/server.py` that returns a short string.
3. Mention it in `prompts/assistant.md` if the assistant needs a hint about when to use it.

Keep tools read-only or reversible. Anything that acts on the world belongs in a job, behind the confirmation.

## Development

```bash
pip install pytest
python -m pytest
```

The tests use a fake `claude` (`tests/fake_claude.py`) and need no network or Echo. `scripts/simulate.py` runs sentences through Amazon's skill simulator against your running bridge.

## License

MIT. Not affiliated with Amazon or Anthropic. Alexa and Echo are trademarks of Amazon; Claude and Claude Code are trademarks of Anthropic.
