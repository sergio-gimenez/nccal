---
name: nccal
description: Read the user's CalDAV/Nextcloud calendars to find free time, and create, move or delete events in the calendars the user allowed. Use when the user asks about their schedule, free slots, or wants something put in their calendar.
version: 0.1.0
license: MIT
metadata:
  hermes:
    tags: [calendar, caldav, nextcloud, scheduling]
    category: productivity
    requires_toolsets: [terminal]
---

# nccal: the user's calendar

`nccal` is already configured. The user decided which calendars you may read and which
you may write, and the tool enforces that. You never handle the password.

## Commands

```
nccal calendars                          what exists and what you're allowed to do on each
nccal list [--from YYYY-MM-DD] [--days 7] [--calendar NAME]
nccal free YYYY-MM-DD [--start 08:00] [--end 21:00] [--min 30]
nccal add --title T --start "YYYY-MM-DD HH:MM" (--duration 45m | --end "YYYY-MM-DD HH:MM")
          [--all-day] [--alarm 30m] [--description TEXT] [--location TEXT] [--calendar NAME]
nccal edit UID [--start …] [--duration …] [--end …] [--title …] [--description …] [--location …]
nccal delete UID
```

Add `--json` when you need to parse the output. Times are in the user's configured
timezone. `list` prints `uid=…` only for events you're allowed to change.

## Exit codes

`0` ok · `2` bad date/duration you passed · `3` **refused by the user's policy** · `4` config ·
`5` server error. On `3`, don't retry and don't look for another way to reach that
calendar: tell the user which calendar you'd need and let them decide.

## How to behave

- **Read before you propose.** When suggesting a time, run `nccal free` for that day (or
  `nccal list`) and propose a real gap, not a guess.
- `free` only knows the calendars you can read. The user may keep some hidden from you
  (`nccal calendars` won't list them), so treat a slot as a proposal, not a booking.
- **Show before you write several events.** List what you'd create (day, time, title)
  and wait for a yes. A single event the user explicitly asked for, create it directly.
- **Move, don't recreate.** To change an event, use `nccal edit UID`. Delete only when the
  user asks for it.
- **Put the useful detail in `--description`**, since that's what the user reads on their
  phone. For a workout, for example, that's warm-up, main set and cool-down.
- **Confirm with the result.** After a write, repeat the day and time `nccal` printed, not
  the one you meant to send.
- Other people's events can appear in shared calendars. Mention only what the user needs
  to know to plan ("you're busy 18:00-19:00"), not the details.
