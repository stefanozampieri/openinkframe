"""Composable dashboard widgets for the 1200x1600 panel.

Grid: 2 columns x 5 rows (cell 548x280, gap 24, margin 40).
Every widget renders as a "tile" (one cell) or a "banner" (full row).
The user arranges them from the web app; layout() flows them into the grid.

Visual language (watch-complication style): rounded cards with thin borders,
270-degree ring scales with a marker dot at the value (never fill bars),
one hero number per widget, labels in plain black.
"""
import datetime
import math
import re
import time

import requests

from render import (BLACK, BLUE, GREEN, PANEL_W, RED, WHITE, YELLOW, font,
                    wrap_text)

MARGIN, GAP = 40, 24
CELL_W, CELL_H, ROWS = 548, 280, 5

# ring gauges: 270-degree sweep with the gap at the bottom
RING_START, RING_SWEEP = 135, 270

WIDGET_NAMES = {
    "greeting": "Greeting", "date": "Date", "temp_gauge": "Temperature gauge",
    "uv": "UV index", "dayparts": "Day forecast", "wind": "Wind",
    "moon": "Moon phase", "sun": "Sunrise & sunset", "news": "News",
}

GREET_LINES = [
    "make today a soft one.",
    "the kettle misses you.",
    "you're somebody's favorite person.",
    "small steps still count.",
    "today has good light in it.",
    "wear the nice one.",
    "something good is on its way.",
    "you looked great yesterday too.",
    "the world can wait five minutes.",
    "there's coffee in your future.",
    "be gentle with yourself today.",
    "go make something lovely.",
]


def greeting(owner, now):
    """(salutation, daily line) — the line shuffles once per day."""
    import hashlib as _h
    hr = now.hour
    sal = ("Good morning" if 5 <= hr < 11 else
           "Hello" if 11 <= hr < 17 else
           "Good evening" if 17 <= hr < 22 else "Sweet dreams")
    idx = int(_h.sha1(now.date().isoformat().encode()).hexdigest(), 16) % len(GREET_LINES)
    return sal, GREET_LINES[idx]

DEFAULT_WIDGETS = [
    {"type": "date", "size": "banner"},
    {"type": "temp_gauge", "size": "tile"}, {"type": "uv", "size": "tile"},
    {"type": "dayparts", "size": "banner"},
    {"type": "wind", "size": "tile"}, {"type": "moon", "size": "tile"},
    {"type": "sun", "size": "banner"},
]


def layout(widgets):
    """Flow widgets into the grid; returns [(widget, (x0,y0,x1,y1)), ...]."""
    out, row, col = [], 0, 0
    for w in widgets:
        if w.get("type") not in WIDGET_NAMES:
            continue
        if w.get("size") == "banner":
            if col > 0:
                row, col = row + 1, 0
            if row >= ROWS:
                break
            y = MARGIN + row * (CELL_H + GAP)
            out.append((w, (MARGIN, y, PANEL_W - MARGIN, y + CELL_H)))
            row += 1
        else:
            if row >= ROWS:
                break
            x = MARGIN + col * (CELL_W + GAP)
            y = MARGIN + row * (CELL_H + GAP)
            out.append((w, (x, y, x + CELL_W, y + CELL_H)))
            col += 1
            if col >= 2:
                row, col = row + 1, 0
    return out


def card(d, box, title=None):
    x0, y0, x1, y1 = box
    d.rounded_rectangle(box, radius=22, outline=BLACK, width=2)
    if title:
        d.text((x0 + 26, y0 + 18), title, font=font(24, bold=True), fill=BLACK)
    return x0, y0, x1, y1


def is_banner(box):
    return (box[2] - box[0]) > CELL_W + 10


# ---------- gauge primitives ----------

def _ring_xy(cx, cy, r, frac):
    a = math.radians(RING_START + RING_SWEEP * frac)
    return cx + math.cos(a) * r, cy + math.sin(a) * r


def ring_scale(d, cx, cy, r, width, segments):
    """segments = [(frac0, frac1, color)]; rounded caps at both extremes."""
    rm = r - width / 2
    for f0, f1, color in segments:
        d.arc([cx - r, cy - r, cx + r, cy + r],
              RING_START + RING_SWEEP * f0, RING_START + RING_SWEEP * f1,
              fill=color, width=width)
    for frac, color in ((0, segments[0][2]), (1, segments[-1][2])):
        px, py = _ring_xy(cx, cy, rm, frac)
        rr = width / 2
        d.ellipse([px - rr, py - rr, px + rr, py + rr], fill=color)


def ring_dot(d, cx, cy, r, width, frac):
    """Value marker: white dot with a black outline riding the scale."""
    frac = max(0.0, min(1.0, frac))
    px, py = _ring_xy(cx, cy, r - width / 2, frac)
    rr = width / 2 + 9
    d.ellipse([px - rr, py - rr, px + rr, py + rr], fill=WHITE, outline=BLACK, width=5)


def dashed_arc(d, cx, cy, r, a0, a1, color, width=4, dashes=16):
    span = (a1 - a0) / dashes
    for i in range(dashes):
        s = a0 + i * span
        d.arc([cx - r, cy - r, cx + r, cy + r], s, s + span * 0.55,
              fill=color, width=width)


def _placeholder(d, box):
    d.text(((box[0] + box[2]) // 2, (box[1] + box[3]) // 2), "—",
           font=font(60), fill=BLACK, anchor="mm")


# ---------------- individual widgets ----------------

def w_greeting(d, img, box, ctx):
    x0, y0, x1, y1 = box
    sal, line = greeting(ctx["settings"].get("owner", ""), ctx["now"])
    owner = ctx["settings"].get("owner", "")
    d.rounded_rectangle(box, radius=22, fill=BLACK)
    d.text((x0 + 44, (y0 + y1) // 2 - 34), (f"{sal}, {owner}." if owner else f"{sal}."),
           font=font(64 if is_banner(box) else 44, bold=True), fill=WHITE, anchor="lm")
    d.text((x0 + 44, (y0 + y1) // 2 + 44), line,
           font=font(36 if is_banner(box) else 28), fill=YELLOW, anchor="lm")


def w_date(d, img, box, ctx):
    x0, y0, x1, y1 = box
    now = ctx["now"]
    d.rounded_rectangle(box, radius=22, fill=BLACK)
    if is_banner(box):
        d.text((x0 + 44, (y0 + y1) // 2), now.strftime("%A"),
               font=font(85, bold=True), fill=WHITE, anchor="lm")
        d.text((x1 - 44, (y0 + y1) // 2), now.strftime("%d %B"),
               font=font(70, bold=True), fill=YELLOW, anchor="rm")
    else:
        d.text(((x0 + x1) // 2, y0 + 55), now.strftime("%A"),
               font=font(44, bold=True), fill=WHITE, anchor="mm")
        d.text(((x0 + x1) // 2, y0 + 145), now.strftime("%d"),
               font=font(110, bold=True), fill=YELLOW, anchor="mm")
        d.text(((x0 + x1) // 2, y0 + 235), now.strftime("%B"),
               font=font(40), fill=WHITE, anchor="mm")


def w_temp_gauge(d, img, box, ctx):
    x0, y0, x1, y1 = card(d, box, "TEMPERATURE")
    wx = ctx.get("wx")
    if not wx:
        return _placeholder(d, box)
    cur = wx["current"]["temperature_2m"]
    tmin = wx["daily"]["temperature_2m_min"][0]
    tmax = wx["daily"]["temperature_2m_max"][0]

    cx = x0 + (CELL_W // 2 if is_banner(box) else (x1 - x0) // 2)
    cy, r, wdt = y0 + 158, 102, 20
    ring_scale(d, cx, cy, r, wdt,
               [(0, 1 / 3, BLUE), (1 / 3, 2 / 3, YELLOW), (2 / 3, 1, RED)])
    frac = 0.5 if tmax == tmin else (cur - tmin) / (tmax - tmin)
    ring_dot(d, cx, cy, r, wdt, frac)

    d.text((cx, cy - 6), f"{round(cur)}°", font=font(80, bold=True),
           fill=BLACK, anchor="mm")
    lx, ly = _ring_xy(cx, cy, r + 4, 0)
    hx, hy = _ring_xy(cx, cy, r + 4, 1)
    d.text((lx + 6, ly + 26), f"{round(tmin)}°", font=font(30, bold=True),
           fill=BLUE, anchor="mm")
    d.text((hx - 6, hy + 26), f"{round(tmax)}°", font=font(30, bold=True),
           fill=RED, anchor="mm")

    if is_banner(box):
        import weather as wxm
        _, label = wxm.describe(wx["current"]["weather_code"])
        tx = x0 + CELL_W + 80
        d.text((tx, cy - 58), label, font=font(48, bold=True), fill=BLACK)
        d.text((tx, cy + 8),
               f"feels like {round(wx['current']['apparent_temperature'])}°",
               font=font(36), fill=BLACK)
        d.text((tx, cy + 62),
               f"humidity {wx['current']['relative_humidity_2m']}%",
               font=font(30), fill=BLACK)


def w_uv(d, img, box, ctx):
    x0, y0, x1, y1 = card(d, box, "UV INDEX")
    wx = ctx.get("wx")
    if not wx:
        return _placeholder(d, box)
    uv = wx["daily"].get("uv_index_max", [0])[0] or 0
    label = "low" if uv < 3 else ("moderate" if uv < 6
                                  else ("high" if uv < 8 else "extreme"))
    cx = x0 + (CELL_W // 2 if is_banner(box) else (x1 - x0) // 2)
    cy, r, wdt = y0 + 158, 102, 20
    ring_scale(d, cx, cy, r, wdt,
               [(0, 3 / 11, GREEN), (3 / 11, 6 / 11, YELLOW),
                (6 / 11, 9 / 11, RED), (9 / 11, 1, BLUE)])
    ring_dot(d, cx, cy, r, wdt, uv / 11)
    d.text((cx, cy - 14), f"{round(uv)}", font=font(84, bold=True),
           fill=BLACK, anchor="mm")
    d.text((cx, cy + 52), label, font=font(30, bold=True), fill=BLACK, anchor="mm")


def w_dayparts(d, img, box, ctx):
    x0, y0, x1, y1 = card(d, box)
    wx = ctx.get("wx")
    if not wx:
        return _placeholder(d, box)
    import weather as wxm
    from modes import _icon
    parts = wxm.day_parts(wx, 0)
    if is_banner(box):
        n = max(1, len(parts))
        cw = (x1 - x0) // n
        for i, p in enumerate(parts):
            cx = x0 + i * cw + cw // 2
            if i:
                d.line([x0 + i * cw, y0 + 24, x0 + i * cw, y1 - 24], fill=BLACK, width=1)
            d.text((cx, y0 + 34), p["label"], font=font(25, bold=True),
                   fill=BLACK, anchor="mm")
            _icon(d, p["icon"], cx, y0 + 106, 38)
            d.text((cx, y0 + 186), f"{p['tmin']}-{p['tmax']}°",
                   font=font(40, bold=True), fill=BLACK, anchor="mm")
            d.text((cx, y0 + 238), f"{p['rain_prob']}%", font=font(28, bold=True),
                   fill=BLUE if p["rain_prob"] >= 30 else BLACK, anchor="mm")
    else:
        rh = (y1 - y0 - 20) // max(1, len(parts))
        for i, p in enumerate(parts):
            ry = y0 + 12 + i * rh + rh // 2
            d.text((x0 + 24, ry), p["label"][:3], font=font(28, bold=True),
                   fill=BLACK, anchor="lm")
            _icon(d, p["icon"], x0 + 178, ry, 24)
            d.text((x0 + 272, ry), f"{p['tmin']}-{p['tmax']}°",
                   font=font(32, bold=True), fill=BLACK, anchor="lm")
            d.text((x1 - 26, ry), f"{p['rain_prob']}%", font=font(28),
                   fill=BLUE if p["rain_prob"] >= 30 else BLACK, anchor="rm")


def w_wind(d, img, box, ctx):
    x0, y0, x1, y1 = card(d, box, "WIND")
    wx = ctx.get("wx")
    if not wx:
        return _placeholder(d, box)
    cur = wx["current"]
    speed = round(cur.get("wind_speed_10m") or 0)
    gust = round(cur.get("wind_gusts_10m") or 0)
    direction = cur.get("wind_direction_10m") or 0

    cx = x0 + (CELL_W // 2 if is_banner(box) else (x1 - x0) // 2)
    cy, r = y0 + 152, 96
    # tick ring, heavier ticks at the cardinals; letters INSIDE the ring
    for k in range(24):
        a = math.radians(k * 15 - 90)
        cardinal = (k % 6 == 0)
        r1 = r - (16 if cardinal else 9)
        d.line([cx + math.cos(a) * r1, cy + math.sin(a) * r1,
                cx + math.cos(a) * r, cy + math.sin(a) * r],
               fill=BLACK, width=5 if cardinal else 2)
    for lab, ang in (("N", -90), ("E", 0), ("S", 90), ("W", 180)):
        a = math.radians(ang)
        d.text((cx + math.cos(a) * (r - 38), cy + math.sin(a) * (r - 38)),
               lab, font=font(22, bold=True), fill=BLACK, anchor="mm")
    # chevron riding the ring where the wind blows toward
    a = math.radians((direction + 180) - 90)
    tx_, ty_ = cx + math.cos(a) * (r + 14), cy + math.sin(a) * (r + 14)
    bx1 = (cx + math.cos(a + math.radians(13)) * (r - 14),
           cy + math.sin(a + math.radians(13)) * (r - 14))
    bx2 = (cx + math.cos(a - math.radians(13)) * (r - 14),
           cy + math.sin(a - math.radians(13)) * (r - 14))
    d.polygon([(tx_, ty_), bx1, bx2], fill=RED)

    d.text((cx, cy - 10), f"{speed}", font=font(72, bold=True), fill=BLACK, anchor="mm")
    d.text((cx, cy + 42), "km/h", font=font(24), fill=BLACK, anchor="mm")
    if is_banner(box):
        gx = x0 + CELL_W + 80
        d.text((gx, cy - 20), f"gusts {gust} km/h", font=font(36), fill=BLACK)
        dirs = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
        d.text((gx, cy + 34), f"from {dirs[int(((direction + 22.5) % 360) // 45)]}",
               font=font(36), fill=BLACK)
    else:
        d.text((x1 - 28, y0 + 20), f"gusts {gust}",
               font=font(24), fill=BLUE, anchor="ra")


def moon_phase(now):
    """0=new, 0.5=full; plus illumination fraction and name."""
    epoch = datetime.datetime(2000, 1, 6, 18, 14)
    days = (now - epoch).total_seconds() / 86400.0
    p = (days % 29.53058867) / 29.53058867
    illum = (1 - math.cos(2 * math.pi * p)) / 2
    names = ["New moon", "Waxing crescent", "First quarter", "Waxing gibbous",
             "Full moon", "Waning gibbous", "Last quarter", "Waning crescent"]
    name = names[int((p * 8 + 0.5) % 8)]
    return p, illum, name


def w_moon(d, img, box, ctx):
    x0, y0, x1, y1 = card(d, box, "MOON")
    p, illum, name = moon_phase(ctx["now"])
    cx, cy, r = x0 + 128, (y0 + y1) // 2 + 12, 80
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=BLACK)
    lit_right = p < 0.5
    half = [90, 270] if not lit_right else [270, 90]
    d.pieslice([cx - r, cy - r, cx + r, cy + r], half[0], half[1], fill=WHITE)
    ew = abs(math.cos(2 * math.pi * p)) * r
    mid_lit = (0.25 < p < 0.75)
    if ew > 2:
        d.ellipse([cx - ew, cy - r, cx + ew, cy + r],
                  fill=WHITE if mid_lit else BLACK)
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=BLACK, width=3)
    tx = x0 + 252
    words = name.split(" ")
    for i, line in enumerate(words):
        d.text((tx, cy - 44 + i * 46), line, font=font(38, bold=True), fill=BLACK)
    d.text((tx, cy - 44 + len(words) * 46 + 8), f"{round(illum * 100)}% lit",
           font=font(30), fill=BLACK)


def _sun_path(d, box_x0, box_x1, y_h, r, ctx, day_idx, wx, labels=True):
    """Sun-path arc: dashed day arc over a horizon line, dot at current time."""
    day = wx["daily"]
    cx = (box_x0 + box_x1) // 2
    d.line([box_x0, y_h, box_x1, y_h], fill=BLACK, width=3)
    dashed_arc(d, cx, y_h, r, 180, 360, BLACK, width=4, dashes=18)

    rise, sets = day["sunrise"][day_idx], day["sunset"][day_idx]
    now = ctx["now"]
    try:
        t0 = datetime.datetime.fromisoformat(rise)
        t1 = datetime.datetime.fromisoformat(sets)
        frac = (now - t0) / (t1 - t0)
    except Exception:
        frac = 0.5
    frac = max(0.02, min(0.98, frac)) if day_idx == 0 else 0.5
    a = math.radians(180 + 180 * frac)
    sx, sy = cx + math.cos(a) * r, y_h + math.sin(a) * r
    d.ellipse([sx - 17, sy - 17, sx + 17, sy + 17], fill=YELLOW, outline=BLACK, width=3)
    if labels:
        d.polygon([(cx - r + 4, y_h + 18), (cx - r - 8, y_h + 36), (cx - r + 16, y_h + 36)],
                  fill=BLACK)
        d.text((cx - r + 28, y_h + 14), rise[11:16], font=font(34), fill=BLACK)
        d.polygon([(cx + r - 4, y_h + 36), (cx + r - 16, y_h + 18), (cx + r + 8, y_h + 18)],
                  fill=RED)
        d.text((cx + r - 28, y_h + 14), sets[11:16], font=font(34), fill=BLACK, anchor="ra")


def w_sun(d, img, box, ctx):
    x0, y0, x1, y1 = card(d, box, "SUN")
    wx = ctx.get("wx")
    if not wx:
        return _placeholder(d, box)
    if is_banner(box):
        _sun_path(d, x0 + 60, x0 + CELL_W - 20, y1 - 78, 118, ctx, 0, wx)
        day = wx["daily"]
        colw = 250
        for i in (1, 2):
            cx = x0 + CELL_W + 60 + (i - 1) * colw + colw // 2
            d.line([cx - colw // 2 - 8, y0 + 24, cx - colw // 2 - 8, y1 - 24],
                   fill=BLACK, width=1)
            name = datetime.date.fromisoformat(day["time"][i]).strftime("%A")
            d.text((cx, y0 + 44), name, font=font(30, bold=True), fill=BLACK, anchor="mm")
            d.polygon([(cx - 86, y0 + 104), (cx - 98, y0 + 122), (cx - 74, y0 + 122)],
                      fill=BLACK)
            d.text((cx - 58, y0 + 96), day["sunrise"][i][11:16], font=font(34), fill=BLACK)
            d.polygon([(cx - 86, y0 + 186), (cx - 98, y0 + 168), (cx - 74, y0 + 168)],
                      fill=RED)
            d.text((cx - 58, y0 + 160), day["sunset"][i][11:16], font=font(34), fill=BLACK)
    else:
        _sun_path(d, x0 + 40, x1 - 40, y1 - 76, 118, ctx, 0, wx)


_news_cache = {"t": 0.0, "url": None, "titles": []}


def news_titles(url, limit=6):
    if _news_cache["titles"] and _news_cache["url"] == url \
            and time.time() - _news_cache["t"] < 3600:
        return _news_cache["titles"]
    try:
        xml = requests.get(url, timeout=10,
                           headers={"User-Agent": "gift-frame/1.0"}).text
        items = re.findall(r"<item>.*?<title>(.*?)</title>", xml, re.S)[:limit]
        titles = []
        for t in items:
            t = re.sub(r"<!\[CDATA\[(.*?)\]\]>", r"\1", t, flags=re.S).strip()
            t = re.sub(r"&amp;", "&", re.sub(r"&#039;|&apos;", "'", t))
            t = re.sub(r"&quot;", '"', t)
            titles.append(t)
        _news_cache.update(t=time.time(), url=url, titles=titles)
    except Exception:
        pass
    return _news_cache["titles"]


def w_news(d, img, box, ctx):
    x0, y0, x1, y1 = card(d, box, "NEWS")
    url = ctx["settings"].get("news_url") or \
        "https://partner-feeds.20min.ch/rss/20minutes"
    titles = news_titles(url)
    if not titles:
        return d.text(((x0 + x1) // 2, (y0 + y1) // 2), "no news feed",
                      font=font(36), fill=BLACK, anchor="mm")
    banner = is_banner(box)
    n = 4 if banner else 3
    fnt = font(30 if banner else 27)
    maxw = x1 - x0 - 96
    y = y0 + 64
    for t in titles[:n]:
        while t and d.textlength(t, font=fnt) > maxw:
            t = t[:-1]
        d.ellipse([x0 + 28, y + 7, x0 + 42, y + 21], fill=RED)
        d.text((x0 + 60, y), t, font=fnt, fill=BLACK)
        y += (52 if banner else 62)


WIDGETS = {
    "greeting": w_greeting, "date": w_date, "temp_gauge": w_temp_gauge,
    "uv": w_uv, "dayparts": w_dayparts, "wind": w_wind, "moon": w_moon,
    "sun": w_sun, "news": w_news,
}
