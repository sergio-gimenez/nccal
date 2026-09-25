"""Minimal CalDAV client: discovery, time-range queries, and PUT/DELETE of single events.

Hrefs are always used exactly as the server returns them and joined with urljoin, never
decoded and re-encoded. Some servers hand out collection names containing literal '+' or
'%28' (Nextcloud does for calendars imported from Google Calendar); libraries that
normalise those paths end up requesting a node that does not exist (HTTP 404).
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import urljoin

import requests
from icalendar import Calendar

from .config import Config

NS = {"d": "DAV:", "c": "urn:ietf:params:xml:ns:caldav"}
PROPFIND_PRINCIPAL = '<d:propfind xmlns:d="DAV:"><d:prop><d:current-user-principal/></d:prop></d:propfind>'
PROPFIND_HOME = ('<d:propfind xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav"><d:prop>'
                 '<c:calendar-home-set/></d:prop></d:propfind>')
PROPFIND_CALS = ('<d:propfind xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav"><d:prop>'
                 '<d:displayname/><d:resourcetype/><c:supported-calendar-component-set/></d:prop></d:propfind>')


class DAVError(Exception):
    pass


class PolicyError(Exception):
    pass


@dataclass(frozen=True)
class CalendarRef:
    name: str
    href: str
    readable: bool
    writable: bool


def _utc(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


class Client:
    def __init__(self, cfg: Config, session: requests.Session | None = None):
        self.cfg = cfg
        self.s = session or requests.Session()
        self.s.auth = (cfg.username, cfg.password)
        self.s.headers["User-Agent"] = "nccal"
        self._calendars: list[CalendarRef] | None = None

    # ------------------------------------------------------------------ http ----
    def _req(self, method: str, href: str, body: str | None = None, depth: str = "0",
             ctype: str = "application/xml; charset=utf-8", ok=(200, 201, 204, 207),
             headers: dict | None = None) -> requests.Response:
        url = urljoin(self.cfg.url + "/", href)
        r = self.s.request(method, url, data=body.encode() if body else None,
                           headers={"Depth": depth, "Content-Type": ctype, **(headers or {})}, timeout=30)
        if r.status_code not in ok:
            raise DAVError(f"{method} {href} -> HTTP {r.status_code}")
        return r

    def _propfind_href(self, href: str, body: str, path: str) -> str | None:
        r = self._req("PROPFIND", href, body)
        node = ET.fromstring(r.content).find(path, NS)
        return node.text.strip() if node is not None and node.text else None

    # ------------------------------------------------------------- discovery ----
    def calendars(self) -> list[CalendarRef]:
        """Every calendar on the account, with the policy applied (hidden ones dropped)."""
        if self._calendars is not None:
            return self._calendars
        principal = None
        for start in (self.cfg.url + "/", "/.well-known/caldav"):
            try:
                principal = self._propfind_href(start, PROPFIND_PRINCIPAL, ".//d:current-user-principal/d:href")
            except (DAVError, ET.ParseError):
                continue
            if principal:
                break
        if not principal:
            raise DAVError(f"no CalDAV principal at {self.cfg.url} (for Nextcloud use https://HOST/remote.php/dav)")
        home = self._propfind_href(principal, PROPFIND_HOME, ".//c:calendar-home-set/d:href")
        if not home:
            raise DAVError("server did not return a calendar-home-set")

        r = self._req("PROPFIND", home, PROPFIND_CALS, depth="1")
        out = []
        policy = self.cfg.policy
        for resp in ET.fromstring(r.content).findall("d:response", NS):
            rt = resp.find(".//d:resourcetype", NS)
            if rt is None or rt.find("c:calendar", NS) is None:
                continue
            comps = {c.get("name") for c in resp.findall(".//c:comp", NS)}
            if comps and "VEVENT" not in comps:
                continue
            name = resp.findtext(".//d:displayname", namespaces=NS) or resp.findtext("d:href", namespaces=NS)
            if name in policy.hide:
                continue
            out.append(CalendarRef(name, resp.findtext("d:href", namespaces=NS),
                                   policy.can_read(name), policy.can_write(name)))
        self._calendars = out
        return out

    def readable(self, names: list[str] | None = None) -> list[CalendarRef]:
        cals = [c for c in self.calendars() if c.readable]
        if names:
            unknown = set(names) - {c.name for c in cals}
            if unknown:
                raise PolicyError(f"not readable or not found: {', '.join(sorted(unknown))}")
            cals = [c for c in cals if c.name in names]
        return cals

    def writable(self, name: str | None = None) -> CalendarRef:
        cals = [c for c in self.calendars() if c.writable]
        if not cals:
            raise PolicyError("no writable calendar configured ([calendars] write = [...])")
        if name is None:
            if len(cals) > 1:
                raise PolicyError(f"several writable calendars, pick one with --calendar: {', '.join(c.name for c in cals)}")
            return cals[0]
        for c in cals:
            if c.name == name:
                return c
        raise PolicyError(f"calendar {name!r} is not writable by policy")

    # ----------------------------------------------------------------- reads ----
    def query(self, cal: CalendarRef, start: datetime, end: datetime):
        """(href, icalendar.Calendar) for every event overlapping [start, end), recurrences expanded by the server."""
        body = (f'<c:calendar-query xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav"><d:prop><d:getetag/>'
                f'<c:calendar-data><c:expand start="{_utc(start)}" end="{_utc(end)}"/></c:calendar-data></d:prop>'
                f'<c:filter><c:comp-filter name="VCALENDAR"><c:comp-filter name="VEVENT">'
                f'<c:time-range start="{_utc(start)}" end="{_utc(end)}"/></c:comp-filter></c:comp-filter></c:filter>'
                f'</c:calendar-query>')
        r = self._req("REPORT", cal.href, body, depth="1")
        for resp in ET.fromstring(r.content).findall("d:response", NS):
            data = resp.findtext(".//c:calendar-data", namespaces=NS)
            if data:
                yield resp.findtext("d:href", namespaces=NS), Calendar.from_ical(data)

    def find(self, uid: str, calendar: str | None = None) -> tuple[CalendarRef, str, Calendar]:
        """Locate an event by UID, searching writable calendars only."""
        cals = [self.writable(calendar)] if calendar else [c for c in self.calendars() if c.writable]
        body = (f'<c:calendar-query xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav"><d:prop><d:getetag/>'
                f'<c:calendar-data/></d:prop><c:filter><c:comp-filter name="VCALENDAR"><c:comp-filter name="VEVENT">'
                f'<c:prop-filter name="UID"><c:text-match collation="i;octet">{_xml_escape(uid)}</c:text-match>'
                f'</c:prop-filter></c:comp-filter></c:comp-filter></c:filter></c:calendar-query>')
        for cal in cals:
            r = self._req("REPORT", cal.href, body, depth="1")
            for resp in ET.fromstring(r.content).findall("d:response", NS):
                data = resp.findtext(".//c:calendar-data", namespaces=NS)
                if data:
                    return cal, resp.findtext("d:href", namespaces=NS), Calendar.from_ical(data)
        raise PolicyError(f"event {uid} not found in a writable calendar")

    # ---------------------------------------------------------------- writes ----
    def put(self, cal: CalendarRef, href: str, ical: str, create: bool) -> None:
        if not cal.writable:  # defence in depth: callers already resolve through writable()
            raise PolicyError(f"calendar {cal.name!r} is not writable by policy")
        # If-None-Match: * makes the server refuse to overwrite an existing resource on create.
        self._req("PUT", href, ical, ctype="text/calendar; charset=utf-8",
                  ok=(201, 204) if create else (200, 201, 204),
                  headers={"If-None-Match": "*"} if create else None)

    def delete(self, cal: CalendarRef, href: str) -> None:
        if not cal.writable:
            raise PolicyError(f"calendar {cal.name!r} is not writable by policy")
        self._req("DELETE", href, ok=(200, 204))


def _xml_escape(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
