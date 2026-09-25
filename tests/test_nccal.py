from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from nccal import cli
from nccal.config import Config, ConfigError, Policy, load
from nccal.dav import Client, PolicyError
from nccal.events import Event, build_ical, free_slots, parse_duration

TZ = ZoneInfo("Europe/Madrid")


# --------------------------------------------------------------- pure logic ----
def test_parse_duration():
    assert parse_duration("45m") == timedelta(minutes=45)
    assert parse_duration("2h") == timedelta(hours=2)
    assert parse_duration("1h30m") == timedelta(minutes=90)
    with pytest.raises(ValueError):
        parse_duration("soon")


def ev(h1, m1, h2, m2, all_day=False):
    d = date(2026, 9, 25)
    return Event(datetime.combine(d, time(h1, m1), TZ), datetime.combine(d, time(h2, m2), TZ),
                 all_day, "Work", "x", "u")


def test_free_slots_merges_overlaps_and_ignores_all_day():
    events = [ev(9, 0, 10, 0), ev(9, 30, 11, 0), ev(0, 0, 0, 0, all_day=True), ev(15, 0, 15, 20)]
    gaps = free_slots(events, date(2026, 9, 25), time(8), time(18), TZ, min_minutes=30)
    assert [(s.strftime("%H:%M"), e.strftime("%H:%M")) for s, e in gaps] == [
        ("08:00", "09:00"), ("11:00", "15:00"), ("15:20", "18:00")]


def test_free_slots_respects_minimum():
    gaps = free_slots([ev(8, 20, 18, 0)], date(2026, 9, 25), time(8), time(18), TZ, min_minutes=30)
    assert gaps == []


def test_build_ical_has_tz_and_alarm():
    s = datetime(2026, 9, 25, 19, 0, tzinfo=TZ)
    ical = build_ical("u1", "Run", s, s + timedelta(hours=1), alarm=timedelta(minutes=30))
    assert "DTSTART;TZID=Europe/Madrid:20260925T190000" in ical
    assert "BEGIN:VALARM" in ical and "TRIGGER:-PT30M" in ical


# ------------------------------------------------------------------- policy ----
def test_policy_hide_beats_wildcard_and_write_implies_read():
    p = Policy(read=frozenset({"*"}), write=frozenset({"Training"}), hide=frozenset({"Partner"}))
    assert p.can_read("Work") and not p.can_read("Partner")
    assert p.can_write("Training") and not p.can_write("Work") and not p.can_write("Partner")
    p = Policy(read=frozenset({"Work"}), write=frozenset({"Training"}))
    assert p.can_read("Training") and not p.can_read("Personal")


def test_config_from_env_and_refuses_world_readable_password(tmp_path, monkeypatch):
    for k in ("NCCAL_CONFIG", "NCCAL_URL", "NCCAL_USERNAME", "NCCAL_PASSWORD", "NCCAL_READ", "NCCAL_WRITE"):
        monkeypatch.delenv(k, raising=False)
    f = tmp_path / "config.toml"
    f.write_text('url = "https://h/remote.php/dav/"\nusername = "a"\npassword = "s3cr3t-pw"\n'
                 '[calendars]\nread = ["Work"]\nwrite = ["Training"]\n')
    f.chmod(0o644)
    with pytest.raises(ConfigError, match="chmod 600"):
        load(f)
    f.chmod(0o600)
    monkeypatch.setenv("NCCAL_WRITE", "Gym, Training")
    cfg = load(f)
    assert cfg.url == "https://h/remote.php/dav"
    assert cfg.policy.write == frozenset({"Gym", "Training"})
    assert "s3cr3t-pw" not in repr(cfg)  # password kept out of repr


# ------------------------------------------------------------ fake CalDAV ----
MULTI = '<?xml version="1.0"?><d:multistatus xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">{}</d:multistatus>'
# Nextcloud names calendars imported from Google like this: literal '+' and '%28' in the node name,
# percent-encoded once more in the href.
TRAINING = "/remote.php/dav/calendars/alice/Training%2b%2528Google%2bCalendar%2bimport%2529/"


def cal_resp(href, name):
    return (f"<d:response><d:href>{href}</d:href><d:propstat><d:prop><d:displayname>{name}</d:displayname>"
            "<d:resourcetype><d:collection/><c:calendar/></d:resourcetype>"
            '<c:supported-calendar-component-set><c:comp name="VEVENT"/></c:supported-calendar-component-set>'
            "</d:prop></d:propstat></d:response>")


class Resp:
    def __init__(self, status, body=""):
        self.status_code, self.content = status, body.encode()


class FakeServer:
    def __init__(self):
        self.calls, self.auth, self.headers = [], None, {}

    def request(self, method, url, data=None, headers=None, timeout=None):
        self.calls.append((method, url, headers or {}))
        if method == "PROPFIND" and url.endswith("/remote.php/dav/"):
            return Resp(207, MULTI.format("<d:response><d:href>/remote.php/dav/</d:href><d:propstat><d:prop>"
                                          "<d:current-user-principal><d:href>/remote.php/dav/principals/users/alice/"
                                          "</d:href></d:current-user-principal></d:prop></d:propstat></d:response>"))
        if method == "PROPFIND" and "principals" in url:
            return Resp(207, MULTI.format("<d:response><d:href>p</d:href><d:propstat><d:prop><c:calendar-home-set>"
                                          "<d:href>/remote.php/dav/calendars/alice/</d:href></c:calendar-home-set>"
                                          "</d:prop></d:propstat></d:response>"))
        if method == "PROPFIND":
            return Resp(207, MULTI.format(cal_resp(TRAINING, "Training")
                                          + cal_resp("/remote.php/dav/calendars/alice/work/", "Work")
                                          + cal_resp("/remote.php/dav/calendars/alice/partner/", "Partner")))
        if method == "PUT":
            return Resp(201)
        return Resp(404)


def client(write=("Training",), hide=("Partner",)):
    cfg = Config("https://h/remote.php/dav", "alice", "pw", TZ,
                 Policy(read=frozenset({"*"}), write=frozenset(write), hide=frozenset(hide)))
    server = FakeServer()
    return Client(cfg, session=server), server


def test_discovery_applies_policy_and_hides():
    c, _ = client()
    names = {x.name: (x.readable, x.writable) for x in c.calendars()}
    assert names == {"Training": (True, True), "Work": (True, False)}


def test_add_uses_href_verbatim_and_never_overwrites(monkeypatch, capsys):
    c, server = client()
    monkeypatch.setattr(cli, "Client", lambda cfg: c)
    monkeypatch.setattr(cli, "load", lambda path: c.cfg)
    assert cli.main(["add", "--title", "Run", "--start", "2026-09-25 19:00", "--duration", "45m"]) == 0
    method, url, headers = server.calls[-1]
    assert method == "PUT"
    assert url.startswith("https://h" + TRAINING)  # not decoded to 'Training+(Google+Calendar+import)'
    assert headers.get("If-None-Match") == "*"
    assert "created 'Run'" in capsys.readouterr().out


def test_writing_outside_policy_is_refused_before_any_request(monkeypatch, capsys):
    c, server = client()
    monkeypatch.setattr(cli, "Client", lambda cfg: c)
    monkeypatch.setattr(cli, "load", lambda path: c.cfg)
    rc = cli.main(["add", "--calendar", "Work", "--title", "x", "--start", "2026-09-25 19:00"])
    assert rc == cli.EXIT_POLICY
    assert not any(m == "PUT" for m, _, _ in server.calls)
    assert "not writable" in capsys.readouterr().err


def test_several_writable_calendars_require_explicit_choice():
    c, _ = client(write=("Training", "Work"))
    with pytest.raises(PolicyError, match="pick one"):
        c.writable()
