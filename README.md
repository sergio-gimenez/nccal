# nccal

<p>
  <a href="https://github.com/sergio-gimenez/nccal/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/sergio-gimenez/nccal/actions/workflows/ci.yml/badge.svg"></a>
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-blue.svg"></a>
  <img alt="Python 3.11+" src="https://img.shields.io/badge/python-3.11%2B-3776ab.svg">
  <img alt="Tested with Nextcloud and Radicale" src="https://img.shields.io/badge/tested%20with-Nextcloud%20%7C%20Radicale-0082c9.svg">
  <img alt="2 dependencies" src="https://img.shields.io/badge/dependencies-2-brightgreen.svg">
  <a href="SKILL.md"><img alt="Agent skill included" src="https://img.shields.io/badge/agent%20skill-SKILL.md-8a2be2.svg"></a>
  <a href="https://ko-fi.com/sergiogimenez"><img alt="Buy me a coffee on Ko-fi" src="https://img.shields.io/badge/Ko--fi-buy%20me%20a%20coffee-FF6433?logo=kofi&logoColor=white"></a>
</p>

A small CalDAV command-line tool for your calendar, with an allowlist that says which calendars may be read and which may be written. I wrote it so an AI agent could plan my training around my real week without being able to touch the rest of my calendar.

![nccal demo: the policy, free slots, creating an event in Training and a refused write to Work](docs/demo.gif)

<sub>Recorded against a throwaway Radicale server with made-up calendars; `demo/` has the script.</sub>

## Why it exists

My self-hosted agent ([Hermes](https://github.com/NousResearch/hermes-agent)) coaches my running and climbing, and it's far more useful when it can see that Tuesday evening already has a meeting before it proposes a session. What I didn't want was an agent that can edit my work calendar, or read my partner's calendar that she shares with me, because whatever the agent reads ends up in a prompt sent to a model provider.

Nextcloud app passwords can't be scoped to a calendar; they unlock the whole account. The existing agent skills I looked at passed the password to `curl -u` on the command line (visible in `ps`), defaulted to UTC, and shipped file and contact commands I didn't want the agent to have. So nccal does calendars only, reads a policy from its config and checks it before every request.

## Install

Python 3.11 or newer.

```sh
uv tool install git+https://github.com/sergio-gimenez/nccal
# or
pipx install git+https://github.com/sergio-gimenez/nccal
```

## Configure

Copy [`config.example.toml`](config.example.toml) to `~/.config/nccal/config.toml` and `chmod 600` it:

```toml
url = "https://cloud.example.com/remote.php/dav"   # Nextcloud; any CalDAV root works
username = "alice"
password_cmd = "pass show nextcloud/nccal"         # or password = "…", or NCCAL_PASSWORD
timezone = "Europe/Madrid"

[calendars]
read  = ["*"]          # every calendar that isn't hidden
write = ["Training"]   # the only place nccal will create, edit or delete
hide  = ["Partner"]    # never read or listed, even with "*"
```

Use an app password (Nextcloud: *Personal settings → Security → Devices & sessions*), never your login password. nccal refuses to start if the config file holds a password and is readable by other users.

Every field has an environment variable that overrides it, which is handy for containers and agents: `NCCAL_URL`, `NCCAL_USERNAME`, `NCCAL_PASSWORD`, `NCCAL_PASSWORD_CMD`, `NCCAL_TIMEZONE`, `NCCAL_READ`, `NCCAL_WRITE`, `NCCAL_HIDE` (lists are comma-separated). `NCCAL_CONFIG` points at a different file.

## Commands

| Command | What it does |
|---|---|
| `nccal calendars` | every calendar the account has, and what the policy allows on each |
| `nccal list [--from DATE] [--days N] [--calendar NAME]` | events in readable calendars, recurring ones expanded by the server |
| `nccal free DATE [--start 08:00] [--end 21:00] [--min 30]` | gaps in the day; all-day events don't count as busy |
| `nccal add --title T --start "YYYY-MM-DD HH:MM" [--duration 45m \| --end …] [--all-day] [--alarm 30m] [--description …] [--location …] [--calendar NAME]` | create an event; `--calendar` is only needed when several calendars are writable |
| `nccal edit UID [--start …] [--duration …] [--title …] …` | change an event, keeping whatever you don't pass |
| `nccal delete UID` | delete an event |

`list` prints the UID next to events you're allowed to change. Every command takes `--json`.

## Using it from an AI agent

Give the agent the binary, not the password. [`SKILL.md`](SKILL.md) is a ready-made skill file (the `SKILL.md` format that Hermes, Claude Code and OpenClaw load) telling the agent how to use nccal and how to behave with a calendar that isn't its own.

Exit codes are stable, so an agent can tell a refusal from a broken network:

| Code | Meaning |
|---|---|
| 0 | ok |
| 2 | bad input (date, duration) |
| 3 | refused by policy: calendar not readable or writable, UID not in a writable calendar |
| 4 | configuration problem |
| 5 | the server answered with an error |

Hidden calendars are invisible to every command, `free` included: an event in a hidden calendar doesn't make that time busy. The demo shows it, since the Partner calendar has a dinner at 19:00 and `free` still offers 17:00-21:00. If you want a calendar to block time without the agent reading it, don't hide it; that's a trade-off you have to choose, and nccal won't make it for you.

Writes to a calendar outside `write` fail before any HTTP request leaves the machine. New events go out with `If-None-Match: *`, so nccal can't overwrite something that already exists by accident.

## What the allowlist does and doesn't protect

nccal enforces the policy, the server doesn't. If your agent has a shell and can read the password, nothing stops it from calling the CalDAV API with `curl` on its own. The allowlist stops mistakes and keeps the agent on a narrow, documented path; it isn't a sandbox.

If you need a hard boundary, create a separate Nextcloud user for the agent and share your calendars with it: read-only for the ones it should see, "can edit" for the one it should write. Point nccal at that user, and Nextcloud itself will refuse everything else, including your files.

## Compatibility

Tested against Nextcloud 32 and Radicale 3.8. Discovery follows RFC 4791 and RFC 6764 (`current-user-principal`, then `calendar-home-set`), so Baïkal and other standard servers should work as well; I haven't tried them, and reports are welcome.

One Nextcloud detail worth knowing: calendars imported from Google Calendar get collection names with a literal `+` and `%28` in them, and the popular `caldav` Python library decodes those paths once too often and gets a 404 for every request. nccal uses hrefs exactly as the server returns them.

## Development

```sh
git clone https://github.com/sergio-gimenez/nccal && cd nccal
python -m venv .venv && .venv/bin/pip install -e '.[test]'
.venv/bin/pytest
```

The tests run against a fake CalDAV server; nothing touches the network. To regenerate the GIF you need `radicale`, `asciinema` and [`agg`](https://github.com/asciinema/agg):

```sh
.venv/bin/pip install radicale
demo/radicale.sh start
asciinema rec --overwrite --cols 100 --rows 26 -c demo/play.sh demo/nccal.cast
agg --font-size 18 --speed 1.15 --theme monokai --last-frame-duration 4 demo/nccal.cast docs/demo.gif
demo/radicale.sh stop
```

## License

MIT
