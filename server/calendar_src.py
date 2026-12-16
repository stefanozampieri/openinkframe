"""Calendar feed for the frame: any published ICS URL, Apple/iCloud included.

Apple has no public read API for iCloud Calendar, and CalDAV needs the Apple
ID plus an app-specific password. The supported read-only route is a
*published* calendar, which Apple serves as a plain ICS feed:

    iPhone   Calendar -> Calendars -> (i) next to the calendar
                      -> Public Calendar -> Share Link
    Mac      Calendar -> right-click the calendar -> Share Calendar...
                      -> Public Calendar -> copy the link
    iCloud   icloud.com/calendar -> broadcast icon -> Public Calendar

That yields webcal://p##-caldav.icloud.com/published/2/<id>, which we fetch
over https. Google ("secret address in iCal format") and Outlook publish the
same shape, so those links work here too.

Two things to know about published Apple calendars: the link is readable by
anyone who has it, and Apple refreshes the feed lazily, so an edit on the
phone can take a while (often ~15 min) to reach us. Neither is fixable from
this side.
"""
import datetime
import time
from zoneinfo import ZoneInfo

DEFAULT_TZ = "Europe/Zurich"
MAX_BYTES = 8 * 1024 * 1024
TTL = 900          # re-fetch the feed at most every 15 min
UA = "gift-frame/1.0 (personal e-ink photo frame)"


class CalendarError(Exception):
    """Something the user can act on — the message is shown in the web UI."""


def normalize_url(url):
    """webcal:// -> https://, and reject anything that isn't a URL we'd fetch."""
    url = (url or "").strip()
    if not url:
        return ""
    if url.startswith("webcal://"):
        url = "https://" + url[len("webcal://"):]
    if not url.startswith(("http://", "https://")):
        raise CalendarError("that doesn't look like a calendar link — it should "
                            "start with webcal:// or https://")
    return url


def local_tz():
    """The frame's wall-clock timezone.

    Settings win; otherwise we reuse the timezone Open-Meteo already resolved
    for the weather city (its response is cached, so this is usually free).
    """
    name = ""
    try:
        import modes
        st = modes.get_settings()
        name = (st.get("tz") or "").strip()
        if not name:
            import weather
            name = weather.forecast(st["lat"], st["lon"]).get("timezone") or ""
    except Exception:
        name = ""
    try:
        return ZoneInfo(name or DEFAULT_TZ)
    except Exception:
        return ZoneInfo(DEFAULT_TZ)


def today():
    return datetime.datetime.now(local_tz()).date()


def now_local():
    return datetime.datetime.now(local_tz())


# ---------------- fetching ----------------

_cache = {}       # url -> parsed feed
_ev_cache = {}    # (url, from, to, limit) -> (feed fetch time, events)
_dav_cache = {}   # caldav key -> (fetched at, events, error)

# CalDAV is a live query with no publishing lag, so it can refresh faster than
# a published feed without gaining anything by hammering Apple.
CALDAV_TTL = 300


def _get(url, force=False):
    """Fetched + parsed Calendar, cached for TTL seconds."""
    hit = _cache.get(url)
    if hit and not force and time.time() - hit["t"] < TTL:
        if hit.get("err"):
            raise CalendarError(hit["err"])
        return hit["cal"]
    try:
        cal = _get_uncached(url)
    except CalendarError as e:
        # cache failures too, so a broken link can't hammer the feed every poll
        _cache[url] = {"t": time.time(), "cal": None, "err": str(e)}
        raise
    _cache[url] = {"t": time.time(), "cal": cal, "err": None}
    return cal


def _get_uncached(url):
    import requests
    from icalendar import Calendar

    try:
        r = requests.get(url, timeout=20, headers={"User-Agent": UA}, stream=True)
    except requests.RequestException:
        raise CalendarError("couldn't reach the calendar — check the link "
                            "or try again in a minute")
    if r.status_code in (401, 403):
        raise CalendarError("the calendar refused us — make sure it's shared "
                            "as a *public* calendar")
    if r.status_code == 404:
        raise CalendarError("that calendar link doesn't exist any more — "
                            "re-share the calendar and paste the new link")
    if not r.ok:
        raise CalendarError(f"the calendar server answered {r.status_code}")

    body = b""
    for chunk in r.iter_content(64 * 1024):
        body += chunk
        if len(body) > MAX_BYTES:
            raise CalendarError("that calendar is enormous — try sharing a "
                                "single calendar rather than all of them")
    if b"BEGIN:VCALENDAR" not in body[:2048].upper():
        raise CalendarError("that link doesn't return a calendar — it should "
                            "be the *public/ICS* link, not the web page")
    try:
        return Calendar.from_ical(body)
    except Exception:
        raise CalendarError("couldn't read that calendar file")


def calendar_name(cal):
    for key in ("X-WR-CALNAME", "NAME"):
        val = cal.get(key)
        if val:
            return str(val)[:60]
    return ""


# ---------------- events ----------------

def _as_local(value, tz):
    """ICS date/datetime -> (value in local tz, all_day flag)."""
    if isinstance(value, datetime.datetime):
        if value.tzinfo is None:            # floating time: it means local
            return value.replace(tzinfo=tz), False
        return value.astimezone(tz), False
    if isinstance(value, datetime.date):
        return value, True
    return None, False


def sort_key(ev, tz=None):
    """Order all-day events (a date) alongside timed ones (a datetime)."""
    tz = tz or local_tz()
    start = ev["start"]
    if isinstance(start, datetime.datetime):
        return (start.date(), 1, start.timetz())
    return (start, 0, datetime.time.min.replace(tzinfo=tz))


def source():
    """Which backend is connected. Private CalDAV wins over a public link."""
    try:
        import apple_cal
        if apple_cal.configured():
            return "caldav"
    except Exception:
        pass
    try:
        import modes
        if (modes.get_settings().get("ics_url") or "").strip():
            return "ics"
    except Exception:
        pass
    return None


def events_between(start_date, end_date, url=None, limit=200):
    """Normalized events overlapping [start_date, end_date] (both dates).

    Returns [] when no calendar is connected; raises CalendarError when one is
    connected but unusable, so the UI can say why. Passing `url` forces the
    ICS path, which is how the settings sheet tests a pasted link.
    """
    tz = local_tz()
    lo = datetime.datetime.combine(start_date, datetime.time.min, tzinfo=tz)
    hi = datetime.datetime.combine(end_date + datetime.timedelta(days=1),
                                   datetime.time.min, tzinfo=tz)

    if url is None and source() == "caldav":
        return _caldav_events(lo, hi, start_date, end_date, tz, limit)

    if url is None:
        import modes
        url = modes.get_settings().get("ics_url") or ""
    url = normalize_url(url)
    if not url:
        return []

    cal = _get(url)
    # expanding recurrences is the expensive part and the long-poll asks for
    # the version every few seconds, so memo it until the feed itself refetches
    ck = (url, start_date, end_date, limit)
    hit = _ev_cache.get(ck)
    if hit and hit[0] == _cache[url]["t"]:
        return hit[1]
    out = _expand(cal, lo, hi, tz, limit)
    if len(_ev_cache) > 32:
        _ev_cache.clear()
    _ev_cache[ck] = (_cache[url]["t"], out)
    return out


def _caldav_events(lo, hi, start_date, end_date, tz, limit):
    """Same normalising as a feed, but the events come from an authenticated
    query instead of a public URL. Failures are cached too, so a wrong
    password can't turn every device poll into a login attempt at Apple."""
    import apple_cal
    ck = ("caldav", start_date, end_date, limit, tuple(apple_cal.selected()))
    hit = _dav_cache.get(ck)
    if hit and time.time() - hit[0] < CALDAV_TTL:
        if hit[2]:
            raise CalendarError(hit[2])
        return hit[1]
    try:
        out = _expand(apple_cal.merged_calendar(lo, hi), lo, hi, tz, limit)
    except (apple_cal.CalDAVError, CalendarError) as e:
        if len(_dav_cache) > 32:
            _dav_cache.clear()
        _dav_cache[ck] = (time.time(), None, str(e))
        raise CalendarError(str(e))
    if len(_dav_cache) > 32:
        _dav_cache.clear()
    _dav_cache[ck] = (time.time(), out, None)
    return out


def _expand(cal, lo, hi, tz, limit):
    """icalendar Calendar -> sorted, de-duplicated, local-time event dicts."""
    import recurring_ical_events
    try:
        raw = recurring_ical_events.of(cal, components=["VEVENT"]).between(lo, hi)
    except Exception:
        raise CalendarError("couldn't expand that calendar's repeating events")

    out, seen = [], set()
    for ev in raw:
        dtstart = ev.get("DTSTART")
        if dtstart is None:
            continue
        start, all_day = _as_local(dtstart.dt, tz)
        if start is None:
            continue
        end = None
        dtend = ev.get("DTEND")
        if dtend is not None:
            end, _ = _as_local(dtend.dt, tz)
        if end is None:
            end = (start + datetime.timedelta(days=1) if all_day
                   else start + datetime.timedelta(hours=1))
        title = str(ev.get("SUMMARY") or "").strip() or "(no title)"
        key = (str(start), title)
        if key in seen:
            continue
        seen.add(key)
        out.append({
            "start": start, "end": end, "all_day": all_day, "title": title,
            "location": str(ev.get("LOCATION") or "").strip(),
        })
        if len(out) >= limit:
            break
    out.sort(key=lambda e: sort_key(e, tz))
    return out


def covers(ev, day):
    """Does this event touch `day`? All-day DTEND is exclusive."""
    if ev["all_day"]:
        start = ev["start"]
        end = ev["end"]
        if isinstance(end, datetime.datetime):
            end = end.date()
        return start <= day < max(end, start + datetime.timedelta(days=1))
    return ev["start"].date() <= day <= ev["end"].date()


def day_events(day=None, url=None):
    day = day or today()
    return [e for e in events_between(day, day, url) if covers(e, day)]


def week_bounds(day=None):
    """Monday..Sunday of the week containing `day`."""
    day = day or today()
    monday = day - datetime.timedelta(days=day.weekday())
    return monday, monday + datetime.timedelta(days=6)


def week_events(day=None, url=None):
    """[(date, [events]), ...] for Monday..Sunday."""
    monday, sunday = week_bounds(day)
    evs = events_between(monday, sunday, url)
    return [(monday + datetime.timedelta(days=i),
             [e for e in evs if covers(e, monday + datetime.timedelta(days=i))])
            for i in range(7)]


def hhmm(ev):
    return "" if ev["all_day"] else ev["start"].strftime("%H:%M")


# ---------------- settings-page helper ----------------

def is_past(ev):
    if ev["all_day"]:
        return ev["start"] < today()
    return ev["end"] < now_local()


def when_label(ev):
    return (ev["start"].strftime("%a %d %b") if ev["all_day"]
            else ev["start"].strftime("%a %d %b, %H:%M"))


def summary(url=None, force=False, days=30):
    """What the web UI shows about a connection: name, how much is in it, and
    the next thing coming up. Never raises — the error goes in the dict."""
    out = {"ok": False, "name": "", "count": 0, "next": None, "error": None}
    try:
        start = today()
        if url is None and source() == "caldav":
            import apple_cal
            chosen = set(apple_cal.selected())
            try:
                cals = apple_cal.list_calendars()
            except apple_cal.CalDAVError as e:
                raise CalendarError(str(e))
            names = [c["name"] for c in cals if not chosen or c["id"] in chosen]
            out["name"] = ", ".join(names[:3]) + ("…" if len(names) > 3 else "")
            evs = events_between(start, start + datetime.timedelta(days=days))
            out.update(count=len(evs), ok=True)
            upcoming = [e for e in evs if not is_past(e)]
            if upcoming:
                out["next"] = {"title": upcoming[0]["title"],
                               "when": when_label(upcoming[0])}
            return out

        if url is None:
            import modes
            url = modes.get_settings().get("ics_url")
        target = normalize_url(url)
        if not target:
            out["error"] = "paste the calendar's public link first"
            return out
        cal = _get(target, force=force)
        out["name"] = calendar_name(cal)
        evs = events_between(start, start + datetime.timedelta(days=days), target)
        out["count"] = len(evs)
        upcoming = [e for e in evs if not is_past(e)]
        if upcoming:
            out["next"] = {"title": upcoming[0]["title"],
                           "when": when_label(upcoming[0])}
        out["ok"] = True
    except CalendarError as e:
        out["error"] = str(e)
    except Exception:
        out["error"] = "couldn't read that calendar"
    return out


def probe(url):
    """Validate a pasted link for the 'connect calendar' UI."""
    res = summary(url, force=True)
    if not res["ok"]:
        raise CalendarError(res["error"] or "couldn't read that calendar")
    return res
