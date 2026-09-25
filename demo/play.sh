#!/usr/bin/env bash
# The scripted session recorded into docs/demo.gif. Run it inside `asciinema rec`:
#   demo/radicale.sh start
#   asciinema rec --overwrite --cols 96 --rows 24 -c demo/play.sh demo/nccal.cast
#   agg --font-size 18 --speed 1.2 demo/nccal.cast docs/demo.gif
set -uo pipefail
cd "$(dirname "$0")"

export NCCAL_CONFIG="$PWD/config.toml" NCCAL_PASSWORD=demo
chmod 600 config.toml
PROMPT=$'\e[1;32m$\e[0m '

type_out() {  # print a command as if typed, then run it
    printf '%s' "$PROMPT"
    local s="$1" i
    for ((i = 0; i < ${#s}; i++)); do printf '%s' "${s:i:1}"; sleep 0.035; done
    printf '\n'
    sleep 0.3
    eval "$1"
    sleep "${2:-2.2}"
}

cat() { if [[ "$1" == ~/.config/nccal/config.toml ]]; then command cat config.toml; else command cat "$@"; fi; }
export PATH="$PWD/../.venv/bin:$PATH"
clear
type_out 'cat ~/.config/nccal/config.toml' 3.2
type_out 'nccal calendars'
type_out 'nccal free 2026-10-01 --min 60' 2.8
type_out 'nccal add --title "Threshold run" --start "2026-10-01 18:00" --duration 45m --alarm 30m' 2.4
type_out 'nccal add --calendar Work --title "Oops" --start "2026-10-01 18:00"; echo "exit code $?"' 3
type_out 'nccal list --from 2026-10-01 --days 1' 4
