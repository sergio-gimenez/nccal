#!/usr/bin/env bash
# Start a throwaway Radicale server with made-up calendars for the README demo.
#   demo/radicale.sh start    run it in the background and seed three calendars
#   demo/radicale.sh stop
# Needs `radicale` (pip install radicale) and curl. Nothing leaves 127.0.0.1.
set -euo pipefail
[[ -d "$(dirname "$0")/../.venv/bin" ]] && export PATH="$(cd "$(dirname "$0")/.." && pwd)/.venv/bin:$PATH"

DIR="${TMPDIR:-/tmp}/nccal-demo"
URL="http://127.0.0.1:5232"
AUTH="demo:demo"

stop() {
    [[ -f "$DIR/pid" ]] && kill "$(cat "$DIR/pid")" 2>/dev/null || true
    rm -rf "$DIR"
}

cal() {  # cal SLUG "Display name"
    curl -sf -u "$AUTH" -X MKCALENDAR "$URL/demo/$1/" -H 'Content-Type: application/xml' --data \
        "<C:mkcalendar xmlns:D=\"DAV:\" xmlns:C=\"urn:ietf:params:xml:ns:caldav\"><D:set><D:prop>
         <D:displayname>$2</D:displayname></D:prop></D:set></C:mkcalendar>" >/dev/null
}

event() {  # event SLUG UID "YYYYMMDDTHHMMSS" "YYYYMMDDTHHMMSS" "Title"
    curl -sf -u "$AUTH" -X PUT "$URL/demo/$1/$2.ics" -H 'Content-Type: text/calendar' --data-binary \
"BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//nccal demo//EN
BEGIN:VEVENT
UID:$2
DTSTAMP:20260901T000000Z
DTSTART;TZID=Europe/Madrid:$3
DTEND;TZID=Europe/Madrid:$4
SUMMARY:$5
END:VEVENT
END:VCALENDAR" >/dev/null
}

start() {
    stop
    mkdir -p "$DIR/storage"
    printf 'demo:demo\n' > "$DIR/users"
    cat > "$DIR/config" <<EOF
[server]
hosts = 127.0.0.1:5232
[auth]
type = htpasswd
htpasswd_filename = $DIR/users
htpasswd_encryption = plain
[storage]
filesystem_folder = $DIR/storage
[rights]
type = owner_only
[logging]
level = warning
EOF
    radicale --config "$DIR/config" >"$DIR/log" 2>&1 &
    echo $! > "$DIR/pid"
    for _ in $(seq 50); do curl -sf -u "$AUTH" -X PROPFIND "$URL/demo/" >/dev/null && break; sleep 0.1; done

    cal training "Training"
    cal work "Work"
    cal partner "Partner"
    event training run1 20261001T073000 20261001T081500 "Easy run 40'"
    event work w1 20261001T090000 20261001T103000 "Sprint planning"
    event work w2 20261001T120000 20261001T130000 "1:1 with Ana"
    event work w3 20261001T160000 20261001T170000 "Design review"
    event partner p1 20261001T190000 20261001T213000 "Dinner at her parents'"
    echo "Radicale demo server on $URL (user demo / password demo)"
}

"${1:-start}"
