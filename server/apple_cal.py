"""Private access to iCloud Calendar over CalDAV.

The published-calendar route (calendar_src) hands out a public link:
unguessable, but unauthenticated and readable forever by anyone who gets hold
of it. This is the private alternative — the Apple ID plus an *app-specific
password*, generated at account.apple.com under Sign-In and Security (needs
two-factor on). Nothing is published, that password can't be used to sign in
interactively or set up a device, and it can be revoked on its own.

Credentials live in data/caldav.json at 0600 — the same place the Spotify
tokens go, gitignored and off the repo. They are never handed back out by the
API; the web UI only ever sees the account name.
"""
import json
import os

import config

BASE = "https://caldav.icloud.com/"
DATA_DIR = config.DATA_DIR
CRED_FILE = os.path.join(DATA_DIR, "caldav.json")


class CalDAVError(Exception):
    """Something the user can act on — shown in the web UI."""


# ---------------- credential storage ----------------

def load():
    try:
        with open(CRED_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def save(user, password, calendars=None):
    data = {"user": user, "password": password, "calendars": calendars or []}
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(CRED_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.chmod(CRED_FILE, 0o600)
    return data


def set_calendars(ids):
    creds = load()
    if not creds:
        raise CalDAVError("connect an Apple ID first")
    return save(creds["user"], creds["password"], list(ids or []))


def forget():
    if os.path.exists(CRED_FILE):
        os.remove(CRED_FILE)


def configured():
    creds = load()
    return bool(creds and creds.get("user") and creds.get("password"))


def account():
    return (load() or {}).get("user", "")


def selected():
    return (load() or {}).get("calendars") or []


# ---------------- talking to iCloud ----------------

def _principal(creds):
    import caldav
    from caldav.lib import error as dav_error
    try:
        client = caldav.DAVClient(url=BASE, username=creds["user"],
                                  password=creds["password"], timeout=25)
        return client.principal()
    except dav_error.AuthorizationError:
        raise CalDAVError(
            "Apple turned that down. Check the Apple ID, and make sure the "
            "password is an app-specific one from account.apple.com — your "
            "normal Apple ID password won't work here.")
    except CalDAVError:
        raise
    except Exception:
        raise CalDAVError("couldn't reach iCloud just now — try again shortly")


def _event_calendars(principal):
    """Only the calendars that actually hold events (skips reminder lists)."""
    out = []
    for cal in principal.calendars():
        try:
            if "VEVENT" not in (cal.get_supported_components() or ["VEVENT"]):
                continue
        except Exception:
            pass          # older/odd servers: assume it takes events
        out.append(cal)
    return out


def list_calendars(creds=None):
    """[{id, name}] for every calendar on the account that holds events."""
    creds = creds or load()
    if not creds:
        raise CalDAVError("connect an Apple ID first")
    try:
        cals = _event_calendars(_principal(creds))
    except CalDAVError:
        raise
    except Exception:
        raise CalDAVError("iCloud gave us a calendar list we couldn't read")
    return [{"id": str(c.url), "name": (c.name or "").strip() or "(unnamed)"}
            for c in cals]


def merged_calendar(lo, hi, creds=None, ids=None):
    """One icalendar Calendar holding every VEVENT in [lo, hi].

    Returned unexpanded, VTIMEZONEs intact, so the caller can run it through
    exactly the same recurrence expansion and normalising as an ICS feed.
    """
    from icalendar import Calendar

    creds = creds or load()
    if not creds:
        raise CalDAVError("connect an Apple ID first")
    ids = set(ids if ids is not None else selected())

    merged = Calendar()
    merged.add("prodid", "-//gift-frame//caldav//EN")
    merged.add("version", "2.0")
    seen_tz = set()
    try:
        for cal in _event_calendars(_principal(creds)):
            if ids and str(cal.url) not in ids:
                continue
            for ev in cal.search(start=lo, end=hi, event=True, expand=False):
                try:
                    sub = Calendar.from_ical(ev.data)
                except Exception:
                    continue
                for comp in sub.subcomponents:
                    if comp.name == "VTIMEZONE":
                        tzid = str(comp.get("TZID", ""))
                        if tzid in seen_tz:
                            continue
                        seen_tz.add(tzid)
                    merged.add_component(comp)
    except CalDAVError:
        raise
    except Exception:
        raise CalDAVError("iCloud dropped the connection while sending events")
    return merged
