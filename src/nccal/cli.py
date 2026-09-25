"""nccal: a CalDAV calendar CLI with a read/write allowlist, built for humans and AI agents."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime, time, timedelta

from . import __version__
from .config import ConfigError, load
from .dav import Client, DAVError, PolicyError
from .events import (Event, build_ical, free_slots, from_ical, new_uid, parse_datetime,
                     parse_duration)

EXIT_POLICY, EXIT_CONFIG, EXIT_SERVER, EXIT_USAGE = 3, 4, 5, 2


def _events(client: Client, start: datetime, end: datetime, names=None) -> list[Event]:
    tz = client.cfg.timezone
    out = []
    for cal in client.readable(names):
        for _, ical in client.query(cal, start, end):
            out.extend(e for e in from_ical(ical, cal.name, tz) if e.end > start and e.start < end
                       or (e.start == e.end and start <= e.start < end))
    return sorted(out, key=lambda e: (e.start, e.calendar, e.title))


def _print_json(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=1))


# ------------------------------------------------------------------ commands ----
def cmd_calendars(client: Client, a) -> None:
    cals = client.calendars()
    if a.json:
        return _print_json([{"name": c.name, "read": c.readable, "write": c.writable} for c in cals])
    for c in cals:
        access = "read/write" if c.writable else "read" if c.readable else "-"
        print(f"{access:<10} {c.name}")


def cmd_list(client: Client, a) -> None:
    tz = client.cfg.timezone
    start = datetime.combine(date.fromisoformat(a.from_) if a.from_ else date.today(), time.min, tz)
    events = _events(client, start, start + timedelta(days=a.days), a.calendar)
    if a.json:
        return _print_json([e.as_dict() for e in events])
    writable = {c.name for c in client.calendars() if c.writable}
    width = min(max((len(e.title) for e in events), default=0), 48)
    day = None
    for e in events:
        if e.start.date() != day:
            day = e.start.date()
            print(f"\n{e.start:%a %Y-%m-%d}")
        when = "all day" if e.all_day else f"{e.start:%H:%M}-{e.end:%H:%M}"
        print(f"  {when:<12} {e.title[:width]:<{width}}  [{e.calendar}]"
              f"{'  @ ' + e.location[:30] if e.location else ''}{'  uid=' + e.uid if e.calendar in writable else ''}")
    if not events:
        print("no events")


def cmd_free(client: Client, a) -> None:
    tz = client.cfg.timezone
    day = date.fromisoformat(a.date)
    lo, hi = time.fromisoformat(a.start), time.fromisoformat(a.end)
    events = _events(client, datetime.combine(day, lo, tz), datetime.combine(day, hi, tz), a.calendar)
    gaps = free_slots(events, day, lo, hi, tz, a.min)
    if a.json:
        return _print_json([{"start": s.isoformat(), "end": e.isoformat(),
                             "minutes": int((e - s).total_seconds() // 60)} for s, e in gaps])
    print(f"{day:%a %Y-%m-%d}, free slots of at least {a.min} min between {a.start} and {a.end}:")
    for s, e in gaps:
        print(f"  {s:%H:%M}-{e:%H:%M} ({int((e - s).total_seconds() // 60)} min)")
    if not gaps:
        print("  none")


def _when(start, end) -> str:
    """Human form: 'Thu 2026-10-01 18:00-18:45', or dates for all-day (end shown inclusive)."""
    if not isinstance(start, datetime):
        last = end - timedelta(days=1)
        return f"{start:%a %Y-%m-%d}" + (f" to {last:%a %Y-%m-%d}" if last != start else "") + " (all day)"
    if start.date() == end.date():
        return f"{start:%a %Y-%m-%d %H:%M}-{end:%H:%M}"
    return f"{start:%a %Y-%m-%d %H:%M} to {end:%a %Y-%m-%d %H:%M}"


def _span(a, tz):
    """(start, end) from --start/--end/--duration/--all-day; dates for all-day, datetimes otherwise."""
    if a.all_day:
        first = date.fromisoformat(a.start)
        last = date.fromisoformat(a.end) if a.end else first
        if last < first:
            raise ValueError("--end is before --start")
        return first, last + timedelta(days=1)
    start = parse_datetime(a.start, tz)
    end = parse_datetime(a.end, tz) if a.end else start + parse_duration(a.duration or "1h")
    if end <= start:
        raise ValueError("end must be after start")
    return start, end


def cmd_add(client: Client, a) -> None:
    cal = client.writable(a.calendar)
    start, end = _span(a, client.cfg.timezone)
    uid = new_uid()
    ical = build_ical(uid, a.title, start, end, description=a.description or "", location=a.location or "",
                      alarm=parse_duration(a.alarm) if a.alarm else None)
    client.put(cal, cal.href.rstrip("/") + f"/{uid}.ics", ical, create=True)
    result = {"uid": uid, "calendar": cal.name, "title": a.title, "start": start.isoformat(), "end": end.isoformat()}
    if a.json:
        return _print_json(result)
    print(f"created '{a.title}' {_when(start, end)} in {cal.name} (uid={uid})")


def cmd_edit(client: Client, a) -> None:
    cal, href, ical = client.find(a.uid, a.calendar)
    comp = next(iter(ical.walk("VEVENT")))
    tz = client.cfg.timezone
    old_start, old_end = comp.decoded("dtstart"), comp.decoded("dtend") if comp.get("dtend") else None
    all_day = not isinstance(old_start, datetime)
    if a.start or a.end or a.duration:
        a.all_day = all_day
        if not a.start:
            a.start = old_start.isoformat() if all_day else old_start.astimezone(tz).strftime("%Y-%m-%d %H:%M")
        if not a.end and not a.duration and old_end is not None:
            length = old_end - old_start
            if all_day:
                a.end = (date.fromisoformat(a.start) + length - timedelta(days=1)).isoformat()
            else:
                a.duration = f"{int(length.total_seconds() // 60)}m"
        start, end = _span(a, tz)
    else:
        start, end = old_start, old_end or old_start
    new = build_ical(a.uid, a.title or str(comp.get("summary", "")), start, end,
                     description=a.description if a.description is not None else str(comp.get("description", "") or ""),
                     location=a.location if a.location is not None else str(comp.get("location", "") or ""))
    client.put(cal, href, new, create=False)
    if a.json:
        return _print_json({"uid": a.uid, "calendar": cal.name, "start": str(start), "end": str(end)})
    print(f"updated {a.uid} in {cal.name}: {_when(start, end)}")


def cmd_delete(client: Client, a) -> None:
    cal, href, _ = client.find(a.uid, a.calendar)
    client.delete(cal, href)
    if a.json:
        return _print_json({"uid": a.uid, "calendar": cal.name, "deleted": True})
    print(f"deleted {a.uid} from {cal.name}")


# ---------------------------------------------------------------------- main ----
def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="nccal", description=__doc__)
    p.add_argument("--config", help="path to config.toml (default ~/.config/nccal/config.toml)")
    p.add_argument("--version", action="version", version=f"nccal {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp):
        sp.add_argument("--json", action="store_true", help="machine-readable output")
        return sp

    common(sub.add_parser("calendars", help="list calendars and what the policy allows")).set_defaults(fn=cmd_calendars)

    s = common(sub.add_parser("list", help="events in readable calendars"))
    s.add_argument("--from", dest="from_", metavar="YYYY-MM-DD", help="first day (default today)")
    s.add_argument("--days", type=int, default=7)
    s.add_argument("--calendar", action="append", help="only this calendar (repeatable)")
    s.set_defaults(fn=cmd_list)

    s = common(sub.add_parser("free", help="free slots on a day"))
    s.add_argument("date", metavar="YYYY-MM-DD")
    s.add_argument("--start", default="08:00")
    s.add_argument("--end", default="21:00")
    s.add_argument("--min", type=int, default=30, help="minimum slot length in minutes")
    s.add_argument("--calendar", action="append")
    s.set_defaults(fn=cmd_free)

    s = common(sub.add_parser("add", help="create an event in a writable calendar"))
    s.add_argument("--title", required=True)
    s.add_argument("--start", required=True, help="'YYYY-MM-DD HH:MM', or YYYY-MM-DD with --all-day")
    s.add_argument("--end")
    s.add_argument("--duration", help="e.g. 45m, 1h30m (default 1h)")
    s.add_argument("--all-day", action="store_true")
    s.add_argument("--calendar", help="required when several calendars are writable")
    s.add_argument("--description")
    s.add_argument("--location")
    s.add_argument("--alarm", help="reminder before start, e.g. 30m")
    s.set_defaults(fn=cmd_add)

    s = common(sub.add_parser("edit", help="change an event in a writable calendar"))
    s.add_argument("uid")
    s.add_argument("--calendar")
    for opt in ("--title", "--start", "--end", "--duration", "--description", "--location"):
        s.add_argument(opt)
    s.set_defaults(fn=cmd_edit, all_day=False)

    s = common(sub.add_parser("delete", help="delete an event from a writable calendar"))
    s.add_argument("uid")
    s.add_argument("--calendar")
    s.set_defaults(fn=cmd_delete)
    return p


def main(argv: list[str] | None = None) -> int:
    a = parser().parse_args(argv)
    try:
        client = Client(load(a.config))
        a.fn(client, a)
    except PolicyError as e:
        print(f"nccal: policy: {e}", file=sys.stderr)
        return EXIT_POLICY
    except ConfigError as e:
        print(f"nccal: config: {e}", file=sys.stderr)
        return EXIT_CONFIG
    except DAVError as e:
        print(f"nccal: server: {e}", file=sys.stderr)
        return EXIT_SERVER
    except ValueError as e:
        print(f"nccal: {e}", file=sys.stderr)
        return EXIT_USAGE
    return 0


if __name__ == "__main__":
    sys.exit(main())
