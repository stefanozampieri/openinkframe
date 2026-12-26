"""Frame builders for each display mode. Each returns a PIL RGB image."""
import datetime
import io
import json
import os

from PIL import Image, ImageDraw

import config
import render
from render import (BLACK, BLUE, GREEN, PANEL_H, PANEL_W, RED, WHITE, YELLOW,
                    fit_panel, font, new_canvas, wrap_text)

DATA_DIR = config.DATA_DIR
PHOTOS_DIR = os.path.join(DATA_DIR, "photos")
MESSAGE_FILE = os.path.join(DATA_DIR, "message.json")
STATE_FILE = os.path.join(DATA_DIR, "state.json")

os.makedirs(PHOTOS_DIR, exist_ok=True)


def _load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _save_json(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f)


def get_state():
    return _load_json(STATE_FILE, {"photo_index": 0, "last_seen": None, "mode": None})


def set_state(**kw):
    st = get_state()
    st.update(kw)
    _save_json(STATE_FILE, st)
    return st


# ---------------- message mode ----------------

def set_message(text, doodle_png: bytes | None = None,
                composed_png: bytes | None = None):
    msg = {"text": text, "ts": datetime.datetime.now().isoformat(timespec="seconds"),
           "composed": bool(composed_png)}
    _save_json(MESSAGE_FILE, msg)
    for name, blob in (("doodle.png", doodle_png), ("composed.png", composed_png)):
        path = os.path.join(DATA_DIR, name)
        if blob:
            with open(path, "wb") as f:
                f.write(blob)
        elif os.path.exists(path):
            os.remove(path)


def message_frame():
    msg = _load_json(MESSAGE_FILE, {"text": "No message yet...\n\nSend one from the web page!", "ts": ""})

    # canvas composition from the web UI: display it full-bleed, pixel-exact
    composed = os.path.join(DATA_DIR, "composed.png")
    if msg.get("composed") and os.path.exists(composed):
        try:
            img = Image.open(composed).convert("RGB")
            if img.size != (PANEL_W, PANEL_H):
                img = fit_panel(img, rotate_landscape=False)
            return img
        except OSError:
            pass

    img, d = new_canvas()

    # header band
    d.rectangle([0, 0, PANEL_W, 130], fill=RED)
    d.text((60, 35), "A message for you", font=font(52, bold=True), fill=WHITE)

    doodle_path = os.path.join(DATA_DIR, "doodle.png")
    has_doodle = os.path.exists(doodle_path)
    text_area_h = 700 if has_doodle else 1250

    fnt = font(72, bold=True)
    lines = wrap_text(d, msg["text"], fnt, PANEL_W - 160)
    # shrink if it doesn't fit
    while len(lines) * 90 > text_area_h and fnt.size > 34:
        fnt = font(fnt.size - 8, bold=True)
        lines = wrap_text(d, msg["text"], fnt, PANEL_W - 160)
    y = 220
    for line in lines:
        d.text((80, y), line, font=fnt, fill=BLACK)
        y += int(fnt.size * 1.25)

    if has_doodle:
        try:
            doodle = Image.open(doodle_path).convert("RGB")
            doodle.thumbnail((PANEL_W - 160, 620), Image.LANCZOS)
            img.paste(doodle, ((PANEL_W - doodle.width) // 2, 1520 - doodle.height))
        except OSError:
            pass

    if msg.get("ts"):
        d.text((60, PANEL_H - 60), f"sent {msg['ts'].replace('T', ' ')[:16]}",
               font=font(32), fill=BLACK)
    return img


# ---------------- photo mode ----------------

def list_photos():
    return sorted(f for f in os.listdir(PHOTOS_DIR)
                  if f.lower().endswith((".jpg", ".jpeg", ".png", ".webp")))


def add_photo(filename, blob: bytes):
    safe = "".join(c for c in filename if c.isalnum() or c in "._-") or "photo.jpg"
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    path = os.path.join(PHOTOS_DIR, f"{stamp}-{safe}")
    Image.open(io.BytesIO(blob)).verify()  # reject non-images
    with open(path, "wb") as f:
        f.write(blob)
    return os.path.basename(path)


def delete_photo(name):
    path = os.path.join(PHOTOS_DIR, os.path.basename(name))
    if os.path.exists(path):
        os.remove(path)
    turns = _load_json(TURNS_FILE, {})
    if turns.pop(os.path.basename(name), None) is not None:
        _save_json(TURNS_FILE, turns)


# Rotation chosen per photo, as clockwise quarter-turns. A photo with no
# entry gets the automatic choice: landscape is turned to fill the panel.
TURNS_FILE = os.path.join(DATA_DIR, "photo_turns.json")
_landscape = {}


def _auto_turns(name):
    if name not in _landscape:
        try:
            with Image.open(os.path.join(PHOTOS_DIR, name)) as im:
                w, h = im.size
                if im.getexif().get(0x0112) in (5, 6, 7, 8):
                    w, h = h, w
            _landscape[name] = w > h
        except Exception:
            return 0
    return 3 if _landscape[name] else 0


def photo_turns():
    """Clockwise quarter-turns each photo is shown with."""
    saved = _load_json(TURNS_FILE, {})
    return {n: saved[n] % 4 if n in saved else _auto_turns(n) for n in list_photos()}


def rotate_photo(name):
    """Turn one photo a quarter clockwise; returns its new turns."""
    saved = _load_json(TURNS_FILE, {})
    cur = saved[name] if name in saved else _auto_turns(name)
    saved[name] = (cur + 1) % 4
    _save_json(TURNS_FILE, saved)
    return saved[name]


def advance_photo(step):
    import time as _t
    photos = list_photos()
    if not photos:
        return
    st = get_state()
    set_state(photo_index=(st.get("photo_index", 0) + step) % len(photos),
              last_rotate=_t.time())


def photo_frame():
    if get_settings().get("art_mode"):
        return art_frame()
    photos = list_photos()
    if not photos:
        img, d = new_canvas()
        d.rectangle([0, 0, PANEL_W, 130], fill=BLUE)
        d.text((60, 35), "Photos", font=font(52, bold=True), fill=WHITE)
        d.text((80, 700), "No photos yet — upload one\nfrom your phone!",
               font=font(60, bold=True), fill=BLACK)
        return img
    idx = get_state().get("photo_index", 0) % len(photos)
    img = render.lift_photo(fit_panel(Image.open(os.path.join(PHOTOS_DIR, photos[idx])),
                                      turns=_load_json(TURNS_FILE, {}).get(photos[idx])))
    img.info["inks"] = "measured"
    return img


# ---------------- art mode (museum piece instead of the photos) ----------

ART_FILE = os.path.join(DATA_DIR, "art.json")
ART_IMG = os.path.join(DATA_DIR, "art.jpg")


def art_state():
    return _load_json(ART_FILE, {"picked_at": 0, "meta": None,
                                 "recent": [], "error": None})


def set_art_stale():
    """Make the next rotate check fetch a fresh piece (the 'another one' button)."""
    state = art_state()
    state["picked_at"] = 0
    _save_json(ART_FILE, state)


def current_art(rotate=True):
    """(metadata, error). Fetches a new piece once the interval has elapsed.

    On failure we keep showing the piece already on the wall and retry in a
    few minutes — a blank frame would be a worse answer than yesterday's art.
    """
    import time as _t
    st = get_settings()
    state = art_state()
    have = bool(state.get("meta")) and os.path.exists(ART_IMG)
    interval = max(5, int(st.get("art_interval_min") or 60)) * 60
    stale = _t.time() - (state.get("picked_at") or 0) >= interval
    # not stale also short-circuits after a failure, so a museum outage backs
    # off instead of being retried on every poll
    if not rotate or not stale:
        return state.get("meta"), (None if have else state.get("error"))

    import art as artmod
    try:
        meta = artmod.pick(exclude=state.get("recent") or [],
                           kind=st.get("art_kind") or "painting")
        blob = artmod.fetch_image(meta["image_id"])
        Image.open(io.BytesIO(blob)).verify()      # reject truncated downloads
        with open(ART_IMG, "wb") as f:
            f.write(blob)
        recent = ([meta["id"]] + [i for i in (state.get("recent") or [])
                                  if i != meta["id"]])[:12]
        _save_json(ART_FILE, {"picked_at": _t.time(), "meta": meta,
                              "recent": recent, "error": None})
        return meta, None
    except Exception as e:
        state["error"] = str(e) or e.__class__.__name__
        state["picked_at"] = _t.time() - interval + 300   # try again in 5 min
        _save_json(ART_FILE, state)
        return state.get("meta"), (None if have else state["error"])


def _prep_art(img):
    """Open the shadows before dithering.

    Museum photography is faithful to canvases that are 150 years dark, and
    the panel is reflective — no backlight to rescue the low end. Straight
    through the ditherer a landscape like this reads as brown mud; lifted, you
    can see into it from across the room. Six inks also lose a little chroma,
    so the colour comes back up a touch too.
    """
    from PIL import ImageEnhance, ImageOps
    # one curve for all channels: stretching each on its own shifts the hues
    img = ImageOps.autocontrast(img.convert("RGB"), cutoff=1, preserve_tone=True)
    img = ImageEnhance.Brightness(img).enhance(1.15)
    img = ImageEnhance.Contrast(img).enhance(1.10)
    return ImageEnhance.Color(img).enhance(1.30)


def art_frame():
    meta, err = current_art(rotate=False)
    if not meta or not os.path.exists(ART_IMG):
        img, d = new_canvas()
        d.rectangle([0, 0, PANEL_W, 130], fill=BLUE)
        d.text((60, 35), "Art", font=font(52, bold=True), fill=WHITE)
        d.text((80, 700), "Fetching the first artwork…\n\n" + (err or ""),
               font=font(52, bold=True), fill=BLACK)
        return img

    # full bleed: crop to the panel's shape rather than letterboxing, and never
    # rotate — a landscape canvas turned on its side is just wrong
    art = _prep_art(fit_panel(Image.open(ART_IMG), rotate_landscape=False))

    who = " · ".join(b for b in (meta.get("artist"), meta.get("date")) if b)
    try:
        import html_dash
        page, box = html_dash.render_art_label({"settings": get_settings()}, meta)
        art.info["inks"] = "measured"
        if box:
            art.info["overlay"] = (page.crop(box), (box[0], box[1]))
        return art
    except Exception:
        pass

    # PIL fallback: the same plaque, measured by hand
    d = ImageDraw.Draw(art)
    f1, f2 = font(32, bold=True), font(26)
    title = meta["title"]
    w = int(max(d.textlength(who, font=f1), d.textlength(title, font=f2)))
    x1, y1 = PANEL_W - 26, PANEL_H - 26
    x0, y0 = x1 - w - 40, y1 - 104
    d.rectangle([x0, y0, x1, y1], fill=WHITE, outline=BLACK, width=3)
    d.text((x1 - 20, y0 + 14), who, font=f1, fill=BLACK, anchor="ra")
    d.text((x1 - 20, y0 + 60), title, font=f2, fill=BLACK, anchor="ra")
    return art


# ---------------- settings (city / calendar, editable from web UI) ----------

# colour themes for the web app: key -> (label, accent, secondary)
ACCENTS = {
    "terracotta": ("Terracotta", "#c67139", "#7a8a5e"),
    "forest":     ("Forest",     "#4d7c5f", "#c08a3e"),
    "ocean":      ("Ocean",      "#2f7a9c", "#c98a4b"),
    "plum":       ("Plum",       "#8b5a96", "#7a8a5e"),
    "rose":       ("Rose",       "#c9566f", "#6f8f86"),
    "ink":        ("Ink",        "#3f4a5c", "#c67139"),
}

DEFAULT_SETTINGS = {"city": "Zurich", "country": "CH",
                    "lat": 47.3769, "lon": 8.5417, "ics_url": "",
                    "photo_rotate": False, "photo_interval_min": 60,
                    "owner": "", "dash_style": "warm",
                    # web app look: line under the title, colour theme
                    "tagline": "", "accent": "terracotta",
                    # calendar: "" until a public ICS link is connected
                    "cal_view": "day", "tz": "",
                    # art mode: museum piece instead of the uploaded photos
                    "art_mode": False, "art_interval_min": 60,
                    "art_kind": "painting",
                    # mm-dd; on this day every power-on greets the owner
                    "birthday": ""}


def get_settings():
    return {**DEFAULT_SETTINGS, **_load_json(os.path.join(DATA_DIR, "settings.json"), {})}


def save_settings(s):
    _save_json(os.path.join(DATA_DIR, "settings.json"), s)


# ---------------- dashboard mode ----------------

def _icon(d, name, cx, cy, r):
    """Simple weather glyphs from primitives."""
    if name in ("sun", "partly"):
        sr = r if name == "sun" else int(r * 0.7)
        sx, sy = (cx, cy) if name == "sun" else (cx - r // 3, cy - r // 3)
        for i in range(12):
            import math
            a = i * math.pi / 6
            d.line([sx + math.cos(a) * (sr + 8), sy + math.sin(a) * (sr + 8),
                    sx + math.cos(a) * (sr + 26), sy + math.sin(a) * (sr + 26)],
                   fill=YELLOW, width=7)
        d.ellipse([sx - sr, sy - sr, sx + sr, sy + sr], fill=YELLOW, outline=BLACK, width=3)
    if name in ("partly", "cloud", "rain", "snow", "storm", "fog"):
        cy2 = cy + (r // 4 if name == "partly" else 0)
        d.ellipse([cx - r, cy2 - r // 3, cx + int(r * 0.2), cy2 + r // 2], fill=WHITE, outline=BLACK, width=4)
        d.ellipse([cx - int(r * 0.4), cy2 - int(r * 0.75), cx + r, cy2 + r // 2], fill=WHITE, outline=BLACK, width=4)
        d.rectangle([cx - r + 4, cy2 + r // 4, cx + r - 4, cy2 + r // 2], fill=WHITE)
        d.line([cx - r + 2, cy2 + r // 2, cx + r - 2, cy2 + r // 2], fill=BLACK, width=4)
    if name == "rain":
        for i, dx in enumerate(range(-r + 20, r, 36)):
            d.line([cx + dx, cy + r // 2 + 16, cx + dx - 12, cy + r // 2 + 52], fill=BLUE, width=7)
    if name == "snow":
        for dx in range(-r + 24, r, 44):
            d.text((cx + dx, cy + r // 2 + 14), "*", font=font(40, bold=True), fill=BLUE)
    if name == "storm":
        d.polygon([(cx, cy + r // 2 + 10), (cx - 26, cy + r // 2 + 60),
                   (cx - 2, cy + r // 2 + 56), (cx - 18, cy + r // 2 + 110),
                   (cx + 22, cy + r // 2 + 46), (cx - 2, cy + r // 2 + 50)], fill=YELLOW, outline=BLACK)
    if name == "fog":
        for i in range(3):
            d.line([cx - r, cy + r // 2 + 18 + i * 18, cx + r, cy + r // 2 + 18 + i * 18],
                   fill=BLACK, width=5)


_agenda_cache = {"t": 0.0, "events": None}


def _agenda_events(max_events=5):
    import time as _t
    if _t.time() - _agenda_cache["t"] < 900:
        return _agenda_cache["events"]
    _agenda_cache["events"] = _agenda_events_uncached(max_events)
    _agenda_cache["t"] = _t.time()
    return _agenda_cache["events"]


def _agenda_events_uncached(max_events=5):
    st = get_settings()
    if not st.get("ics_url"):
        return None
    try:
        import recurring_ical_events
        import requests as rq
        from icalendar import Calendar
        cal = Calendar.from_ical(rq.get(st["ics_url"], timeout=10).content)
        start = datetime.datetime.now()
        end = start + datetime.timedelta(days=7)
        events = recurring_ical_events.of(cal).between(start, end)
        out = []
        for ev in sorted(events, key=lambda e: str(e.get("DTSTART").dt)):
            dt = ev.get("DTSTART").dt
            all_day = not isinstance(dt, datetime.datetime)
            out.append({"when": dt, "all_day": all_day,
                        "title": str(ev.get("SUMMARY", "(no title)"))})
            if len(out) >= max_events:
                break
        return out
    except Exception:
        return []


def _sun_glyph(d, x, y, up=True):
    """Little sunrise/sunset marker: half sun on a horizon line + arrow."""
    d.pieslice([x - 16, y - 16, x + 16, y + 16], 180, 360, fill=YELLOW, outline=BLACK)
    d.line([x - 26, y, x + 26, y], fill=BLACK, width=3)
    ax = x + 38
    if up:
        d.polygon([(ax, y - 14), (ax - 9, y + 2), (ax + 9, y + 2)], fill=BLACK)
    else:
        d.polygon([(ax, y + 2), (ax - 9, y - 14), (ax + 9, y - 14)], fill=RED)


def dashboard_frame():
    import weather as wx
    import widgets as wg
    st = get_settings()
    now = datetime.datetime.now()

    ctx = {"now": now, "settings": st, "wx": None}
    try:
        ctx["wx"] = wx.forecast(st["lat"], st["lon"])
    except Exception:
        pass

    conf = st.get("widgets") or wg.DEFAULT_WIDGETS

    # preferred renderer: real HTML/CSS via headless Chromium
    try:
        import html_dash
        return html_dash.render_frame(ctx, conf)
    except Exception:
        pass  # fall back to the PIL renderer below

    img, d = new_canvas()
    for w, box in wg.layout(conf):
        try:
            wg.WIDGETS[w["type"]](d, img, box, ctx)
        except Exception:
            d.rectangle(box, outline=BLACK, width=3)
            d.text(((box[0] + box[2]) // 2, (box[1] + box[3]) // 2), "—",
                   font=font(50), fill=BLACK, anchor="mm")
    return img


def _dashboard_frame_legacy():
    import weather as wx
    st = get_settings()
    now = datetime.datetime.now()
    img, d = new_canvas()

    d.rectangle([0, 0, PANEL_W, 150], fill=BLACK)
    d.text((60, 40), now.strftime("%A, %B %d"), font=font(56, bold=True), fill=WHITE)
    d.text((PANEL_W - 60, 55), st["city"], font=font(44), fill=WHITE, anchor="ra")
    d.rectangle([0, 150, PANEL_W, 162], fill=RED)

    try:
        data = wx.forecast(st["lat"], st["lon"])
        cur = data["current"]
        icon, label = wx.describe(cur["weather_code"])

        # ---- current conditions ----
        _icon(d, icon, 220, 400, 120)
        d.text((430, 230), f"{round(cur['temperature_2m'])}°",
               font=font(190, bold=True), fill=BLACK)
        d.text((440, 490), label, font=font(56, bold=True), fill=BLACK)
        d.text((440, 570), f"feels like {round(cur['apparent_temperature'])}°   "
                           f"humidity {cur['relative_humidity_2m']}%   "
                           f"wind {round(cur['wind_speed_10m'])} km/h",
               font=font(34), fill=BLACK)

        # ---- today, in four day-parts ----
        parts = wx.day_parts(data, 0)
        n = max(1, len(parts))
        gap = 20
        cw = (PANEL_W - 80 - gap * (n - 1)) // n
        y0 = 680
        for i, p in enumerate(parts):
            x = 40 + i * (cw + gap)
            d.rectangle([x, y0, x + cw, y0 + 420], outline=BLACK, width=3)
            d.text((x + cw // 2, y0 + 34), p["label"],
                   font=font(30, bold=True), fill=BLACK, anchor="mm")
            d.line([x + 20, y0 + 62, x + cw - 20, y0 + 62], fill=BLACK, width=2)
            _icon(d, p["icon"], x + cw // 2, y0 + 150, 48)
            d.text((x + cw // 2, y0 + 262), f"{p['tmin']}-{p['tmax']}°",
                   font=font(46, bold=True), fill=BLACK, anchor="mm")
            d.text((x + cw // 2, y0 + 326), f"wind {p['wind']}",
                   font=font(29), fill=BLACK, anchor="mm")
            rain = f"{p['rain_prob']}%" + (f" · {p['rain_mm']}mm" if p["rain_mm"] >= 0.5 else "")
            d.text((x + cw // 2, y0 + 378), rain,
                   font=font(29, bold=True),
                   fill=BLUE if p["rain_prob"] >= 30 else BLACK, anchor="mm")

        # ---- sun & next days ----
        y1 = 1210
        d.text((60, y1 - 70), "SUN & NEXT DAYS", font=font(38, bold=True), fill=BLACK)
        d.rectangle([60, y1 - 16, 400, y1 - 8], fill=RED)
        day = data["daily"]
        colw = (PANEL_W - 80) // 3
        for i in range(min(3, len(day["time"]))):
            x = 40 + i * colw
            name = "Today" if i == 0 else \
                datetime.date.fromisoformat(day["time"][i]).strftime("%A")
            d.text((x + colw // 2, y1 + 20), name,
                   font=font(38, bold=True), fill=BLACK, anchor="mm")
            ic, _ = wx.describe(day["weather_code"][i])
            _icon(d, ic, x + colw // 2 - 70, y1 + 105, 40)
            d.text((x + colw // 2 + 55, y1 + 105),
                   f"{round(day['temperature_2m_min'][i])}-{round(day['temperature_2m_max'][i])}°",
                   font=font(40, bold=True), fill=BLACK, anchor="mm")
            _sun_glyph(d, x + 60, y1 + 210, up=True)
            d.text((x + 125, y1 + 192), day["sunrise"][i][11:16],
                   font=font(38), fill=BLACK)
            _sun_glyph(d, x + 60, y1 + 290, up=False)
            d.text((x + 125, y1 + 272), day["sunset"][i][11:16],
                   font=font(38), fill=BLACK)
    except Exception:
        d.text((80, 400), "Weather unavailable", font=font(60, bold=True), fill=RED)

    return img


# ---------------- spotify mode ----------------

LAST_TRACK_FILE = os.path.join(DATA_DIR, "last_track.json")


def spotify_frame():
    import spotify as sp

    img, d = new_canvas()
    d.rectangle([0, 0, PANEL_W, 130], fill=GREEN)
    d.text((60, 35), "Now playing", font=font(52, bold=True), fill=BLACK)

    if not sp.configured() or not sp.connected():
        if sp.configured():
            import qrcode
            login = f"{sp.BASE_URL}/spotify/login"   # asks for the owner login
            qr = qrcode.make(login, box_size=16, border=2).convert("RGB")
            img.paste(qr, ((PANEL_W - qr.width) // 2, 350))
            d.text((PANEL_W // 2, 260), "One-time Spotify login needed",
                   font=font(52, bold=True), fill=BLACK, anchor="mm")
            d.text((PANEL_W // 2, 420 + qr.height),
                   "scan this, or open the link below", font=font(40), fill=BLACK, anchor="mm")
            d.text((PANEL_W // 2, 490 + qr.height), login,
                   font=font(28), fill=BLUE, anchor="mm")
        else:
            d.text((80, 700), "Spotify not configured yet", font=font(56, bold=True), fill=BLACK)
        return img

    try:
        now = sp.currently_playing()
        if now:
            _save_json(LAST_TRACK_FILE, now)
        else:
            now = _load_json(LAST_TRACK_FILE, None)
        if not now:
            d.text((80, 700), "Nothing playing yet...", font=font(60, bold=True), fill=BLACK)
            return img

        if now.get("art_url"):
            art = Image.open(io.BytesIO(sp.fetch_art(now["art_url"]))).convert("RGB")
            art = art.resize((1080, 1080), Image.LANCZOS)
            img.paste(art, (60, 200))

        def fit(s, fnt, maxw):
            if d.textlength(s, font=fnt) <= maxw:
                return s
            while s and d.textlength(s + "…", font=fnt) > maxw:
                s = s[:-1]
            return s + "…"

        # song QR bottom-right: scan to open the track on your phone
        text_w = PANEL_W - 120
        if now.get("url"):
            import qrcode
            qr = qrcode.make(now["url"], box_size=8, border=2).convert("RGB")
            qr = qr.resize((250, 250), Image.NEAREST)
            img.paste(qr, (PANEL_W - 50 - 250, 1305))
            d.text((PANEL_W - 50 - 125, 1580), "scan for the song",
                   font=font(24), fill=BLACK, anchor="mm")
            text_w = PANEL_W - 120 - 280

        f1, f2, f3 = font(64, bold=True), font(48), font(38)
        d.text((60, 1330), fit(now["track"], f1, text_w), font=f1, fill=BLACK)
        d.text((60, 1425), fit(now["artists"], f2, text_w), font=f2, fill=BLACK)
        d.text((60, 1495), fit(now["album"], f3, text_w), font=f3, fill=BLUE)
        if not now.get("playing"):
            d.rectangle([950, 40, 1150, 96], fill=WHITE)
            d.text((965, 46), "paused", font=font(36, bold=True), fill=BLACK)
    except Exception:
        d.text((80, 700), "Spotify error — will retry", font=font(56, bold=True), fill=RED)
    return img


# ---------------- calendar mode ----------------

NO_CALENDAR = ("Open this frame's web app, then Settings → Apple Calendar, "
               "and sign in with an Apple ID or paste a calendar link.")


def calendar_payload():
    """(view, payload, error) — payload is a day's events or a week's days."""
    import calendar_src as cs
    st = get_settings()
    view = "week" if st.get("cal_view") == "week" else "day"
    if not cs.source():
        return view, [], NO_CALENDAR
    try:
        return view, (cs.week_events() if view == "week" else cs.day_events()), None
    except cs.CalendarError as e:
        return view, [], str(e)
    except Exception:
        return view, [], "That calendar couldn't be read."


def calendar_frame():
    import calendar_src as cs
    view, payload, err = calendar_payload()
    ctx = {"settings": get_settings(), "today": cs.today(), "now": cs.now_local()}
    try:
        import html_dash
        return html_dash.render_calendar(ctx, view, payload, err)
    except Exception:
        pass

    img, d = new_canvas()
    d.rectangle([0, 0, PANEL_W, 150], fill=BLUE)
    d.text((60, 42), "Calendar", font=font(56, bold=True), fill=WHITE)
    if err:
        y = 300
        for line in wrap_text(d, err, font(46, bold=True), PANEL_W - 160):
            d.text((80, y), line, font=font(46, bold=True), fill=BLACK)
            y += 62
        return img
    rows = ([(cs.hhmm(e) or "all day", e["title"]) for e in payload[:12]] if view == "day"
            else [(day.strftime("%a %d"),
                   ", ".join(e["title"] for e in evs) or "—") for day, evs in payload])
    if not rows:
        d.text((80, 700), "Nothing on today", font=font(64, bold=True), fill=BLACK)
        return img
    y = 230
    for when, title in rows:
        d.text((70, y), when, font=font(40, bold=True), fill=RED)
        d.text((330, y), title[:30], font=font(40), fill=BLACK)
        y += 92
    return img


# ---------------- birthday (a once-a-year easter egg) ----------------

BOOT_GAP_S = 60          # device polls every ~25 s; a longer silence = reboot


def _frame_tz():
    """The frame's wall clock, without touching the network — this runs on
    every device poll."""
    from zoneinfo import ZoneInfo
    try:
        return ZoneInfo((get_settings().get("tz") or "").strip() or "Europe/Zurich")
    except Exception:
        from zoneinfo import ZoneInfo
        return ZoneInfo("Europe/Zurich")


def birthday_today():
    md = (get_settings().get("birthday") or "").strip()
    return bool(md) and datetime.datetime.now(_frame_tz()).strftime("%m-%d") == md


def birthday_checkin(fresh_boot=False):
    """Called on every device request. On the birthday, a fresh appearance
    switches the frame to the greeting — however it got here:

      * the device's first poll after boot carries an empty version string
        (its RAM is cleared, so it has nothing to compare against);
      * a gap in the polling means it was off, rebooting, or offline;
      * the first contact after midnight greets a frame that was never
        unplugged at all.

    Returns True when the override was set, so the caller can bump() and
    wake any in-flight long-poll immediately.
    """
    if not birthday_today():
        return False
    st = get_state()
    if st.get("pending_override") == "birthday":
        return False
    today = datetime.datetime.now(_frame_tz()).date().isoformat()
    gap = None
    if st.get("last_seen"):
        try:
            gap = (datetime.datetime.now()
                   - datetime.datetime.fromisoformat(st["last_seen"])).total_seconds()
        except ValueError:
            pass
    came_back = gap is None or gap > BOOT_GAP_S
    first_today = st.get("birthday_greeted") != today
    if not (fresh_boot or came_back or first_today):
        return False
    set_state(pending_override="birthday", birthday_greeted=today)
    return True


BIRTHDAY_IMG = os.path.join(DATA_DIR, "birthday.png")


def birthday_frame():
    # a hand-made card (data/birthday.png) beats the generated one
    if os.path.exists(BIRTHDAY_IMG):
        try:
            return fit_panel(Image.open(BIRTHDAY_IMG), rotate_landscape=False)
        except OSError:
            pass
    st = get_settings()
    # the pill prints the birthday itself, not whatever day this renders on —
    # a preview the night before shouldn't say the wrong date
    now = datetime.datetime.now(_frame_tz())
    try:
        m, d = (st.get("birthday") or "").split("-")
        date = datetime.date(now.year, int(m), int(d))
    except (ValueError, AttributeError):
        date = now.date()
    ctx = {"settings": st, "date": date}
    try:
        import html_dash
        return html_dash.render_birthday(ctx)
    except Exception:
        pass
    # PIL fallback: still a proper greeting, just plainer
    img, d = new_canvas()
    owner = (st.get("owner") or "").strip() or "to you"
    d.rectangle([0, 0, PANEL_W, 240], fill=RED)
    d.text((PANEL_W // 2, 120), "HAPPY BIRTHDAY", font=font(76, bold=True),
           fill=WHITE, anchor="mm")
    d.text((PANEL_W // 2, 640), owner + "!", font=font(210, bold=True),
           fill=RED, anchor="mm")
    d.text((PANEL_W // 2, 860), "hip hip hooray — today is all yours",
           font=font(48), fill=BLACK, anchor="mm")
    import random
    rng = random.Random(1508)
    for _ in range(120):
        x, y = rng.randint(20, PANEL_W - 20), rng.randint(980, PANEL_H - 30)
        r = rng.randint(6, 14)
        d.ellipse([x - r, y - r, x + r, y + r],
                  fill=rng.choice([RED, YELLOW, BLUE, GREEN]))
    return img


# ---------------- access mode (long-press on any frame button) ----------

def access_frame(url=None, title="Send to this frame",
                 sub="drawings and photos, from your phone", action="scan to open"):
    """Full-screen QR page for whoever is at the frame. By default the family
    invite link; app.py also uses it for the one-time owner setup link."""
    if url is None:
        import auth
        url = f"{config.PUBLIC_BASE_URL}/join/{auth.guest_code()}"
    try:
        import html_dash
        return html_dash.render_access(url, title, sub, action)
    except Exception:
        pass
    # PIL fallback
    import qrcode
    img, d = new_canvas()
    d.rectangle([0, 0, PANEL_W, 220], fill=RED)
    d.text((60, 60), title, font=font(72, bold=True), fill=WHITE)
    d.text((60, 155), sub, font=font(36), fill=WHITE)
    qr = qrcode.make(url, box_size=18, border=2).convert("RGB")
    img.paste(qr, ((PANEL_W - qr.width) // 2, 330))
    d.text((PANEL_W // 2, 400 + qr.height), action,
           font=font(48, bold=True), fill=BLACK, anchor="mm")
    return img


BUILDERS = {
    "dashboard": dashboard_frame,
    "spotify": spotify_frame,
    "message": message_frame,
    "photo": photo_frame,
    "calendar": calendar_frame,
    "birthday": birthday_frame,
    "access": access_frame,
}
MODES = list(BUILDERS)


# ---------------- cheap content versions (for 15s device polling) ----------

def content_version(mode):
    """Version string that changes iff the mode's frame would change.
    Must be cheap: no frame rendering, external data served from caches."""
    import hashlib

    def h(s):
        return hashlib.sha1(s.encode()).hexdigest()[:12]

    today = datetime.date.today().isoformat()

    if mode == "message":
        msg = _load_json(MESSAGE_FILE, {})
        mt = 0.0
        for name in ("doodle.png", "composed.png"):
            p = os.path.join(DATA_DIR, name)
            if os.path.exists(p):
                mt += os.path.getmtime(p)
        return h(f"{msg.get('ts', '')}:{mt}")

    if mode == "photo":
        import time as _t
        st = get_settings()
        if st.get("art_mode"):
            # the hourly swap happens here: this is what the device polls
            meta, err = current_art(rotate=True)
            return h(f"art{render.PHOTO_PIPELINE}:{(meta or {}).get('id')}:"
                     f"{art_state().get('picked_at')}:{err or ''}")
        photos = list_photos()
        # slideshow: advance while the frame is actually in photo mode
        # (this is polled every few seconds by the device's long-poll)
        if st.get("photo_rotate") and len(photos) > 1:
            state = get_state()
            last = state.get("last_rotate") or 0
            if not last:
                set_state(last_rotate=_t.time())
            elif _t.time() - last >= st.get("photo_interval_min", 60) * 60:
                set_state(photo_index=(state.get("photo_index", 0) + 1) % len(photos),
                          last_rotate=_t.time())
        idx = get_state().get("photo_index", 0)
        turn = _load_json(TURNS_FILE, {}).get(photos[idx % len(photos)]) if photos else None
        return h(f"p{render.PHOTO_PIPELINE}:{idx}:{','.join(photos)}" + (f":t{turn}" if turn is not None else ""))

    if mode == "dashboard":
        import json as _json
        st = get_settings()
        try:
            import weather as wx
            data = wx.forecast(st["lat"], st["lon"])  # cached 1 h -> hourly refresh
            wxs = (str(data.get("current")) + str(data.get("daily"))
                   + str(data.get("hourly", {}).get("temperature_2m", "")))
        except Exception:
            wxs = "wx-err"
        import widgets as wg
        conf = st.get("widgets") or wg.DEFAULT_WIDGETS
        news = ""
        if any(w.get("type") == "news" for w in conf):
            news = str(wg.news_titles(st.get("news_url") or
                       "https://partner-feeds.20min.ch/rss/20minutes"))
        greet = ""
        if any(w.get("type") == "greeting" for w in conf):
            greet = str(wg.greeting(st.get("owner", ""), datetime.datetime.now()))
        return h(f"{today}:{st['city']}:{wxs}:{_json.dumps(conf)}:{news}"
                 f":{st.get('dash_style', 'warm')}:{st.get('owner', '')}:{greet}")

    if mode == "birthday":
        st = get_settings()
        mt = os.path.getmtime(BIRTHDAY_IMG) if os.path.exists(BIRTHDAY_IMG) else 0
        return h(f"bday:{datetime.datetime.now(_frame_tz()).date()}"
                 f":{st.get('owner', '')}:{mt}")

    if mode == "calendar":
        import calendar_src as cs
        view, payload, err = calendar_payload()
        day = cs.today().isoformat()
        if err:
            return h(f"cal-err:{day}:{err}")
        if view == "week":
            sig = ";".join(f"{d}|" + ",".join(f"{cs.hhmm(e)}~{e['title']}" for e in evs)
                           for d, evs in payload)
        else:
            sig = ";".join(f"{cs.hhmm(e)}~{e['title']}" for e in payload)
        return h(f"cal:{view}:{day}:{sig}")

    if mode == "spotify":
        import spotify as sp
        if not (sp.configured() and sp.connected()):
            return "unconfigured"
        try:
            now = sp.currently_playing()
            if now:
                _save_json(LAST_TRACK_FILE, now)
            else:
                now = _load_json(LAST_TRACK_FILE, None)
            if not now:
                return "idle"
            return h(f"{now['track']}:{now['artists']}:{now.get('playing')}")
        except Exception:
            return "spotify-err"

    return "unknown"
