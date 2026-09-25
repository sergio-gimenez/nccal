"""Pure event logic: parsing, normalising VEVENTs, free-slot computation, building iCalendar."""
from __future__ import annotations

import re
import uuid
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from icalendar import Alarm, Calendar, Event as ICalEvent


@dataclass(frozen=True)
class Event:
    start: datetime
    end: datetime
    all_day: bool
    calendar: str
    title: str
    uid: str
    location: str = ""
    description: str = ""

    def as_dict(self) -> dict:
        d = asdict(self)
        d["start"], d["end"] = self.start.isoformat(), self.end.isoformat()
        return d


def parse_duration(s: str) -> timedelta:
    m = re.fullmatch(r"\s*(?:(\d+)h)?\s*(?:(\d+)m)?\s*", s or "")
    if not m or not any(m.groups()):
        raise ValueError(f"bad duration {s!r} (use 45m, 2h, 1h30m)")
    return timedelta(hours=int(m.group(1) or 0), minutes=int(m.group(2) or 0))


def parse_datetime(s: str, tz: ZoneInfo) -> datetime:
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M"):
        try:
            return datetime.strptime(s.strip(), fmt).replace(tzinfo=tz)
        except ValueError:
            pass
    raise ValueError(f"bad datetime {s!r} (use 'YYYY-MM-DD HH:MM')")


def _localise(value, tz: ZoneInfo):
    if isinstance(value, datetime):
        return value.astimezone(tz) if value.tzinfo else value.replace(tzinfo=tz)
    return value  # a date: all-day


def from_ical(cal: Calendar, calendar_name: str, tz: ZoneInfo) -> list[Event]:
    out = []
    for comp in cal.walk("VEVENT"):
        start = _localise(comp.decoded("dtstart"), tz)
        all_day = not isinstance(start, datetime)
        if comp.get("dtend"):
            end = _localise(comp.decoded("dtend"), tz)
        elif comp.get("duration"):
            end = start + comp.decoded("duration")
        else:
            end = start + (timedelta(days=1) if all_day else timedelta(0))
        if all_day:
            start, end = datetime.combine(start, time.min, tz), datetime.combine(end, time.min, tz)
        out.append(Event(start, end, all_day, calendar_name, str(comp.get("summary", "")),
                         str(comp.get("uid", "")), str(comp.get("location", "") or ""),
                         str(comp.get("description", "") or "")))
    return out


def free_slots(events: list[Event], day: date, start: time, end: time, tz: ZoneInfo,
               min_minutes: int = 30) -> list[tuple[datetime, datetime]]:
    """Gaps of at least `min_minutes` inside [start, end] on `day`. All-day events don't block."""
    lo, hi = datetime.combine(day, start, tz), datetime.combine(day, end, tz)
    busy = sorted((max(e.start, lo), min(e.end, hi)) for e in events
                  if not e.all_day and e.end > lo and e.start < hi)
    gaps, cursor = [], lo
    for s, e in busy:
        if s - cursor >= timedelta(minutes=min_minutes):
            gaps.append((cursor, s))
        cursor = max(cursor, e)
    if hi - cursor >= timedelta(minutes=min_minutes):
        gaps.append((cursor, hi))
    return gaps


def new_uid() -> str:
    # 48 random bits: short enough to type in `nccal edit`, and collisions are not a
    # realistic concern within one person's calendars.
    return f"nccal-{uuid.uuid4().hex[:12]}"


def build_ical(uid: str, title: str, start, end, *, description: str = "", location: str = "",
               alarm: timedelta | None = None, dtstamp: datetime | None = None) -> str:
    """One VEVENT. `start`/`end` are datetimes (timed) or dates (all-day, end exclusive)."""
    cal = ICalEvent()
    cal.add("uid", uid)
    cal.add("summary", title)
    cal.add("dtstart", start)
    cal.add("dtend", end)
    cal.add("dtstamp", dtstamp or datetime.now(ZoneInfo("UTC")))
    if description:
        cal.add("description", description)
    if location:
        cal.add("location", location)
    if alarm:
        a = Alarm()
        a.add("action", "DISPLAY")
        a.add("description", title)
        a.add("trigger", -alarm)
        cal.add_component(a)
    wrapper = Calendar()
    wrapper.add("prodid", "-//nccal//EN")
    wrapper.add("version", "2.0")
    wrapper.add_component(cal)
    return wrapper.to_ical().decode()
