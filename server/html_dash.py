"""HTML/CSS dashboard: modern web design rendered by headless Chromium to a
1200x1600 screenshot, then dithered by the normal pipeline.

Design language: gradient hero header, color-washed cards, gradient ring
gauges, sky-tinted day-part tiles. Gradients dither beautifully on the
Spectra 6 panel (same mechanism as photos); text stays pure black/white so
the neutral-snap post-process keeps it print-sharp.
"""
import datetime
import math
import os
import subprocess
import sys
import tempfile
from html import escape as esc

from PIL import Image

APP_DIR = os.path.dirname(os.path.abspath(__file__))

# ---------- svg helpers ----------

def _pol(cx, cy, r, deg):
    a = math.radians(deg)
    return cx + r * math.cos(a), cy + r * math.sin(a)


def _arc(cx, cy, r, a0, a1):
    x0, y0 = _pol(cx, cy, r, a0)
    x1, y1 = _pol(cx, cy, r, a1)
    large = 1 if (a1 - a0) > 180 else 0
    return f"M {x0:.1f} {y0:.1f} A {r} {r} 0 {large} 1 {x1:.1f} {y1:.1f}"


RING_START, RING_SWEEP = 135, 270
_uid = [0]


def ring_svg(segments, frac, center_html, lo=None, hi=None, size=252):
    """270-degree ring of SOLID ink-color segments (zero dither noise) with
    rounded caps at the extremes and a white marker dot at the value."""
    c, r, sw = size / 2, size / 2 - 24, 24
    parts = []
    for f0, f1, color in segments:
        parts.append(f'<path d="{_arc(c, c, r, RING_START + RING_SWEEP * f0, RING_START + RING_SWEEP * f1)}" '
                     f'stroke="{color}" stroke-width="{sw}" fill="none"/>')
    for f, color in ((0, segments[0][2]), (1, segments[-1][2])):
        px, py = _pol(c, c, r, RING_START + RING_SWEEP * f)
        parts.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="{sw/2}" fill="{color}"/>')
    frac = max(0.0, min(1.0, frac))
    px, py = _pol(c, c, r, RING_START + RING_SWEEP * frac)
    parts.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="19" fill="#fff" '
                 f'stroke="#000" stroke-width="6"/>')
    svg = f'<svg width="{size}" height="{size}">{"".join(parts)}</svg>'
    ends = ""
    if lo is not None:
        x0, y0 = _pol(c, c, r, RING_START)
        x1, y1 = _pol(c, c, r, RING_START + RING_SWEEP)
        ends = (f'<div class="glo" style="left:{x0-30:.0f}px;top:{y0+18:.0f}px">{lo}</div>'
                f'<div class="ghi" style="left:{x1-30:.0f}px;top:{y1+18:.0f}px">{hi}</div>')
    return (f'<div class="gauge" style="width:{size}px;height:{size}px">{svg}'
            f'<div class="gcenter">{center_html}</div>{ends}</div>')


ICONS = {
    "sun": '<circle cx="12" cy="12" r="5.2" fill="#ffb300"/>'
           '<circle cx="12" cy="12" r="5.2" fill="none" stroke="#e07000" stroke-width="1"/>'
           + "".join(f'<line x1="{12+7.2*math.cos(math.radians(a)):.1f}" y1="{12+7.2*math.sin(math.radians(a)):.1f}" '
                     f'x2="{12+10*math.cos(math.radians(a)):.1f}" y2="{12+10*math.sin(math.radians(a)):.1f}" '
                     f'stroke="#ff9500" stroke-width="2.2" stroke-linecap="round"/>' for a in range(0, 360, 45)),
    "partly": '<circle cx="9" cy="8.6" r="4.2" fill="#ffb300"/>'
              '<path d="M7 18a4 4 0 0 1 .5-8 5 5 0 0 1 9.5 1.5 3.5 3.5 0 0 1 0 6.5z" fill="#eef4ff" stroke="#5b7ba6" stroke-width="1.4"/>',
    "cloud": '<path d="M6 18a4.5 4.5 0 0 1 .6-9A5.5 5.5 0 0 1 17 10.6 4 4 0 0 1 17 18z" fill="#e8eef8" stroke="#5b7ba6" stroke-width="1.5"/>',
    "rain": '<path d="M6 14a4.5 4.5 0 0 1 .6-9A5.5 5.5 0 0 1 17 6.6 4 4 0 0 1 17 14z" fill="#dfe9fa" stroke="#4a6ea8" stroke-width="1.4"/>'
            + "".join(f'<line x1="{x}" y1="16.5" x2="{x-1.6}" y2="21" stroke="#1f6fff" stroke-width="2.4" stroke-linecap="round"/>'
                      for x in (8, 12.5, 17)),
    "snow": '<path d="M6 14a4.5 4.5 0 0 1 .6-9A5.5 5.5 0 0 1 17 6.6 4 4 0 0 1 17 14z" fill="#eef2fb" stroke="#4a6ea8" stroke-width="1.4"/>'
            '<text x="6.5" y="22.5" font-size="9" fill="#1f6fff">✻</text><text x="13" y="22.5" font-size="9" fill="#1f6fff">✻</text>',
    "storm": '<path d="M6 13a4.5 4.5 0 0 1 .6-9A5.5 5.5 0 0 1 17 5.6 4 4 0 0 1 17 13z" fill="#cfd8ea" stroke="#3d5580" stroke-width="1.4"/>'
             '<polygon points="12,12.5 8.5,19 11.5,19 10,23.5 15.5,17 12.5,17 14,12.5" fill="#ffb300" stroke="#c77400" stroke-width="1"/>',
    "fog": "".join(f'<line x1="4" y1="{y}" x2="20" y2="{y}" stroke="#7d8aa0" stroke-width="2" stroke-linecap="round"/>'
                   for y in (9, 13, 17)),
}


def icon_svg(name, px):
    return (f'<svg width="{px}" height="{px}" viewBox="0 0 24 24">'
            f'{ICONS.get(name, ICONS["cloud"])}</svg>')


# ---------- themes ----------
# Each style stays within the panel's happy zone: solid inks, warm gradients,
# flat tints with enough chroma to survive the neutral-snap.

THEMES = {
    "warm": {
        "gfonts": "Inter:wght@400;600;800",
        "fh": "'Inter','Segoe UI',Roboto,sans-serif",
        "fb": "'Inter','Segoe UI',Roboto,sans-serif",
        "rad": "32px", "card_border": "1.5px solid #000", "card_bg": "#fff",
        "hero_bg": "linear-gradient(115deg,#ff2200 0%,#ff7a00 60%,#ffb300 100%)",
        "hero_fg": "#fff", "hero_sub": "#ffee00",
        "labelcase": "none", "labelspace": "2.5px",
        "dp_border": "none",
        "dot_bg": "#ff3355", "dot_rad": "50%",
        "dp": {"MORNING": "#ffe3ae", "MIDDAY": "#a3d6ff",
               "AFTERNOON": "#ffc27a", "EVENING": "#101018"},
    },
    "technical": {
        "gfonts": "IBM+Plex+Mono:wght@400;600;700",
        "fh": "'IBM Plex Mono',monospace", "fb": "'IBM Plex Mono',monospace",
        "rad": "10px", "card_border": "2px solid #000", "card_bg": "#fff",
        "hero_bg": "#000", "hero_fg": "#fff", "hero_sub": "#ffee00",
        "labelcase": "uppercase", "labelspace": "3px",
        "dp_border": "2px solid #000",
        "dot_bg": "#000", "dot_rad": "0",
        "dp": {"MORNING": "#fff", "MIDDAY": "#fff",
               "AFTERNOON": "#fff", "EVENING": "#fff"},
    },
    "chill": {
        "gfonts": "Caprasimo&family=Figtree:wght@400;600;700",
        "fh": "'Caprasimo',serif", "fb": "'Figtree',sans-serif",
        "rad": "44px", "card_border": "none", "card_bg": "#ffeecb",
        "hero_bg": "#ffd98f", "hero_fg": "#000", "hero_sub": "#ff0000",
        "labelcase": "lowercase", "labelspace": "1px",
        "dp_border": "none",
        "dot_bg": "#ff0000", "dot_rad": "50%",
        "dp": {"MORNING": "#ffe9c0", "MIDDAY": "#bfe0ff",
               "AFTERNOON": "#ffd6a0", "EVENING": "#14141e"},
    },
}


# ---------- widget builders ----------

def h_greeting(ctx, banner):
    from widgets import greeting
    owner = ctx["settings"].get("owner", "")
    sal, line = greeting(owner, ctx["now"])
    who = f"{sal}, {owner}." if owner else f"{sal}."
    if banner:
        return ('<div class="card hero-card" style="justify-content:center;gap:10px;padding:0 54px">'
                f'<div class="dow" style="font-size:62px">{who}</div>'
                f'<div class="hsub" style="color:var(--hero-sub)">{line}</div></div>')
    return ('<div class="card hero-card center-col" style="gap:10px;padding:26px">'
            f'<div style="font-family:var(--fh);font-size:42px;font-weight:800;'
            f'text-align:center;line-height:1.2">{who}</div>'
            f'<div class="hsub" style="color:var(--hero-sub);text-align:center;'
            f'font-size:24px">{line}</div></div>')


def h_date(ctx, banner):
    now = ctx["now"]
    city = ctx["settings"].get("city", "")
    wx = ctx.get("wx")
    cond = ""
    if wx:
        import weather as wxm
        _, label = wxm.describe(wx["current"]["weather_code"])
        cond = f'{label} · {round(wx["current"]["temperature_2m"])}°'
    if banner:
        return ('<div class="card hero-card banner-flex">'
                f'<div><div class="dow">{now.strftime("%A")}</div>'
                f'<div class="hsub">{cond}</div></div>'
                f'<div style="text-align:right"><div class="dmy">{now.strftime("%d %B")}</div>'
                f'<div class="hsub">{city}</div></div></div>')
    return ('<div class="card hero-card center-col">'
            f'<div style="font-family:var(--fh);font-size:40px;font-weight:800">{now.strftime("%A")}</div>'
            f'<div style="font-family:var(--fh);font-size:106px;font-weight:800;'
            f'color:var(--hero-sub);line-height:1">{now.strftime("%d")}</div>'
            f'<div class="hsub">{now.strftime("%B")} · {city}</div></div>')


def h_temp(ctx, banner):
    wx = ctx["wx"]
    cur = wx["current"]["temperature_2m"]
    tmin = wx["daily"]["temperature_2m_min"][0]
    tmax = wx["daily"]["temperature_2m_max"][0]
    frac = 0.5 if tmax == tmin else (cur - tmin) / (tmax - tmin)
    center = f'<div class="hero">{round(cur)}°</div>'
    g = ring_svg([(0, 1 / 3, "#0000ff"), (1 / 3, 2 / 3, "#ffee00"), (2 / 3, 1, "#ff0000")],
                 frac, center, lo=f"{round(tmin)}°", hi=f"{round(tmax)}°")
    side = ""
    if banner:
        import weather as wxm
        _, label = wxm.describe(wx["current"]["weather_code"])
        side = (f'<div class="side"><div class="big">{label}</div>'
                f'<div class="pill pill-warm">feels like {round(wx["current"]["apparent_temperature"])}°</div>'
                f'<div class="pill pill-cool">humidity {wx["current"]["relative_humidity_2m"]}%</div></div>')
    return (f'<div class="card wash-warm"><div class="label">TEMPERATURE</div>'
            f'<div class="crow">{g}{side}</div></div>')


def h_uv(ctx, banner):
    wx = ctx["wx"]
    uv = wx["daily"].get("uv_index_max", [0])[0] or 0
    word = "low" if uv < 3 else ("moderate" if uv < 6 else ("high" if uv < 8 else "extreme"))
    center = (f'<div class="hero">{round(uv)}</div><div class="gword">{word}</div>')
    g = ring_svg([(0, 3 / 11, "#00cc00"), (3 / 11, 6 / 11, "#ffee00"),
                  (6 / 11, 9 / 11, "#ff0000"), (9 / 11, 1, "#0000ff")], uv / 11, center)
    return (f'<div class="card wash-gold"><div class="label">UV INDEX</div>'
            f'<div class="crow">{g}</div></div>')


def h_dayparts(ctx, banner):
    import weather as wxm
    parts = wxm.day_parts(ctx["wx"], 0)
    dp_sky = ctx.get("_theme", THEMES["warm"])["dp"]
    if banner:
        cols = []
        for p in parts:
            dark = p["label"] == "EVENING" and dp_sky["EVENING"] != "#fff"
            rain = f'{p["rain_prob"]}%' + (f' · {p["rain_mm"]}mm' if p["rain_mm"] >= 0.5 else "")
            cols.append(
                f'<div class="dp{" dp-dark" if dark else ""}" style="background:{dp_sky[p["label"]]}">'
                f'<div class="dplabel">{p["label"]}</div>'
                f'{icon_svg(p["icon"], 66)}'
                f'<div class="dptemp">{p["tmin"]}–{p["tmax"]}°</div>'
                f'<div class="dprain">{rain}</div></div>')
        return f'<div class="card no-pad"><div class="dprow">{"".join(cols)}</div></div>'
    rows = []
    for p in parts:
        dark = p["label"] == "EVENING" and dp_sky["EVENING"] != "#fff"
        rows.append(
            f'<div class="dprowline">'
            f'<span class="dpchip{" dp-dark" if dark else ""}" '
            f'style="background:{dp_sky[p["label"]]}">{p["label"][:3]}</span>'
            f'{icon_svg(p["icon"], 40)}'
            f'<span class="dptemp" style="font-size:30px">{p["tmin"]}–{p["tmax"]}°</span>'
            f'<span class="dprain" style="margin-left:auto">{p["rain_prob"]}%</span></div>')
    return (f'<div class="card"><div class="label">TODAY</div>'
            f'<div class="dplist">{"".join(rows)}</div></div>')


def h_wind(ctx, banner):
    wx = ctx["wx"]
    cur = wx["current"]
    speed = round(cur.get("wind_speed_10m") or 0)
    gust = round(cur.get("wind_gusts_10m") or 0)
    direction = cur.get("wind_direction_10m") or 0
    size, c, r = 252, 126, 98
    parts = [f'<circle cx="{c}" cy="{c}" r="{r+14}" fill="#dff0ff"/>']
    for k in range(24):
        a = k * 15 - 90
        cardinal = k % 6 == 0
        r0 = r - (15 if cardinal else 8)
        x0, y0 = _pol(c, c, r0, a)
        x1, y1 = _pol(c, c, r, a)
        parts.append(f'<line x1="{x0:.1f}" y1="{y0:.1f}" x2="{x1:.1f}" y2="{y1:.1f}" '
                     f'stroke="#0b3d66" stroke-width="{4 if cardinal else 1.6}" stroke-linecap="round"/>')
    for lab, ang in (("N", -90), ("E", 0), ("S", 90), ("W", 180)):
        x, y = _pol(c, c, r - 32, ang)
        parts.append(f'<text x="{x:.0f}" y="{y+7:.0f}" text-anchor="middle" font-size="20" '
                     f'font-weight="700" fill="#0b3d66">{lab}</text>')
    a = (direction + 180) - 90
    tx, ty = _pol(c, c, r + 15, a)
    b1 = _pol(c, c, r - 13, a + 13)
    b2 = _pol(c, c, r - 13, a - 13)
    parts.append(f'<polygon points="{tx:.0f},{ty:.0f} {b1[0]:.0f},{b1[1]:.0f} '
                 f'{b2[0]:.0f},{b2[1]:.0f}" fill="#ff3355"/>')
    gauge = (f'<div class="gauge" style="width:{size}px;height:{size}px">'
             f'<svg width="{size}" height="{size}">{"".join(parts)}</svg>'
             f'<div class="gcenter"><div class="hero" style="font-size:64px">{speed}</div></div></div>')
    dirs = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
    side = (f'<div class="side"><div class="pill pill-cool">gusts {gust} km/h</div>'
            f'<div class="pill pill-cool">from {dirs[int(((direction + 22.5) % 360) // 45)]}</div></div>') if banner else ""
    gustnote = "" if banner else f'<div class="corner">gusts {gust}</div>'
    return (f'<div class="card wash-blue"><div class="label">WIND · KM/H</div>{gustnote}'
            f'<div class="crow">{gauge}{side}</div></div>')


def h_moon(ctx, banner):
    from widgets import moon_phase
    p, illum, name = moon_phase(ctx["now"])
    r = 74
    lit_right = p < 0.5
    ew = abs(math.cos(2 * math.pi * p)) * r
    mid_lit = 0.25 < p < 0.75
    half = f'M {r},0 A {r},{r} 0 0 {1 if lit_right else 0} {r},{2*r} Z'
    stars = "".join(f'<circle cx="{x}" cy="{y}" r="{rr}" fill="{col}"/>'
                    for x, y, rr, col in ((18, 22, 2.6, "#fff"), (36, 9, 1.8, "#ffee00"),
                                          (132, 30, 2.4, "#fff"), (146, 12, 1.6, "#fff"),
                                          (12, 118, 2.0, "#ffee00"), (140, 128, 2.7, "#fff")))
    svg = (f'<svg width="{2*r+8}" height="{2*r+8}"><g transform="translate(4,4)">{stars}'
           f'<circle cx="{r}" cy="{r}" r="{r-2}" fill="#000"/>'
           f'<path d="{half}" fill="#fffbe8"/>'
           f'<ellipse cx="{r}" cy="{r}" rx="{ew:.0f}" ry="{r-2}" fill="{"#fffbe8" if mid_lit else "#000"}"/>'
           f'<circle cx="{r}" cy="{r}" r="{r-2}" fill="none" stroke="#fff" stroke-width="3"/></g></svg>')
    return (f'<div class="card card-night"><div class="label label-light">MOON</div>'
            f'<div class="crow">{svg}<div class="side"><div class="big">{name}</div>'
            f'<div class="mut-light">{round(illum*100)}% illuminated</div></div></div></div>')


def h_sun(ctx, banner):
    wx = ctx["wx"]
    day = wx["daily"]
    rise, sets = day["sunrise"][0], day["sunset"][0]
    now = ctx["now"]
    try:
        t0 = datetime.datetime.fromisoformat(rise)
        t1 = datetime.datetime.fromisoformat(sets)
        frac = max(0.02, min(0.98, (now - t0) / (t1 - t0)))
    except Exception:
        frac = 0.5
    _uid[0] += 1
    gid = f"sg{_uid[0]}"
    w, hh, r = 440, 186, 152
    cx, cy = w / 2, hh - 18
    sx, sy = _pol(cx, cy, r, 180 + 180 * frac)
    glow = (f'<defs><linearGradient id="{gid}" x1="0" y1="0" x2="0" y2="1">'
            f'<stop offset="0%" stop-color="#ffd54d"/>'
            f'<stop offset="100%" stop-color="#ff8a3d"/></linearGradient></defs>')
    arc_fill = (_arc(cx, cy, r, 180, 360) + f" L {cx + r} {cy} Z")
    svg = (f'<svg width="{w}" height="{hh}">{glow}'
           f'<path d="{arc_fill}" fill="url(#{gid})" opacity="0.9"/>'
           f'<path d="{_arc(cx, cy, r, 180, 360)}" stroke="#c75300" stroke-width="3" '
           f'stroke-dasharray="10 8" fill="none"/>'
           f'<line x1="8" y1="{cy}" x2="{w-8}" y2="{cy}" stroke="#000" stroke-width="3.5"/>'
           f'<circle cx="{sx:.0f}" cy="{sy:.0f}" r="16" fill="#fff" stroke="#000" stroke-width="4"/></svg>')
    times = (f'<div class="suntimes"><span>▲ {rise[11:16]}</span>'
             f'<span style="float:right">▼ {sets[11:16]}</span></div>')
    left = f'<div class="sunwrap">{svg}{times}</div>'
    if not banner:
        return f'<div class="card wash-gold"><div class="label">SUN</div>{left}</div>'
    cols = ""
    for i in (1, 2):
        name = datetime.date.fromisoformat(day["time"][i]).strftime("%A")
        cols += (f'<div class="suncol"><div class="dplabel dark-label">{name}</div>'
                 f'<div class="mid">▲ {day["sunrise"][i][11:16]}</div>'
                 f'<div class="mid">▼ {day["sunset"][i][11:16]}</div></div>')
    return (f'<div class="card wash-gold"><div class="label">SUN</div>'
            f'<div class="crow" style="gap:44px">{left}{cols}</div></div>')


def h_news(ctx, banner):
    from widgets import news_titles
    url = ctx["settings"].get("news_url") or "https://partner-feeds.20min.ch/rss/20minutes"
    titles = news_titles(url)
    if not titles:
        return '<div class="card center-col"><div class="mid">no news feed</div></div>'
    n = 4 if banner else 3
    lis = "".join(f'<li>{t}</li>' for t in titles[:n])
    return (f'<div class="card"><div class="label">NEWS</div>'
            f'<ul class="news{"" if banner else " small"}">{lis}</ul></div>')


BUILDERS = {"greeting": h_greeting, "date": h_date, "temp_gauge": h_temp,
            "uv": h_uv, "dayparts": h_dayparts, "wind": h_wind, "moon": h_moon,
            "sun": h_sun, "news": h_news}

def css_for(t):
    return f"""
@import url('https://fonts.googleapis.com/css2?family={t["gfonts"]}&display=swap');
:root {{ --fh:{t["fh"]}; --fb:{t["fb"]}; --rad:{t["rad"]};
        --card-border:{t["card_border"]}; --card-bg:{t["card_bg"]};
        --hero-bg:{t["hero_bg"]}; --hero-fg:{t["hero_fg"]}; --hero-sub:{t["hero_sub"]};
        --labelcase:{t["labelcase"]}; --labelspace:{t["labelspace"]};
        --dp-border:{t["dp_border"]}; --dot-bg:{t["dot_bg"]}; --dot-rad:{t["dot_rad"]}; }}
""" + CSS


CSS = """
* { margin:0; padding:0; box-sizing:border-box; }
body { width:1200px; height:1600px; background:#fff; color:#111;
       font-family:var(--fb); overflow:hidden; }
.grid { display:grid; grid-template-columns:minmax(0,1fr) minmax(0,1fr);
        grid-auto-rows:280px; gap:24px; padding:40px; }
.banner { grid-column: span 2; min-width:0; }
.cell { min-width:0; }
.card { position:relative; width:100%; height:100%; border-radius:var(--rad);
        padding:20px 26px; overflow:hidden; display:flex; flex-direction:column;
        background:var(--card-bg); border:var(--card-border); }
.card.no-pad { padding:14px; }
.hero-card { background:var(--hero-bg); color:var(--hero-fg); border:none;
             justify-content:center; }
.hero-card.banner-flex { flex-direction:row; align-items:center;
                         justify-content:space-between; padding:0 54px; }
.card-night { background:#000; color:#fff; border:none; }
.dow, .dmy, .hero, .big, .dptemp { font-family:var(--fh); }
.dow { font-size:80px; font-weight:800; letter-spacing:-2px; }
.dmy { font-size:58px; font-weight:800; color:var(--hero-sub); }
.hsub { font-size:30px; font-weight:600; opacity:.94; margin-top:6px; }
.label { position:absolute; top:20px; left:26px; font-size:20px; font-weight:800;
         letter-spacing:var(--labelspace); text-transform:var(--labelcase);
         color:#000; z-index:2; }
.label-light { color:#fff; }
.corner { position:absolute; top:20px; right:26px; font-size:20px; font-weight:700;
          color:#0b3d66; z-index:2; }
.crow { flex:1; display:flex; align-items:center; justify-content:center; gap:36px;
        margin-top:12px; }
.gauge { position:relative; flex:none; }
.gcenter { position:absolute; inset:0; display:flex; flex-direction:column;
           align-items:center; justify-content:center; }
.hero { font-size:72px; font-weight:800; letter-spacing:-2px; line-height:1; }
.gword { font-size:24px; font-weight:700; margin-top:4px; }
.glo,.ghi { position:absolute; width:60px; text-align:center; font-size:24px; font-weight:800; }
.glo { color:#1f6fff; } .ghi { color:#ff3355; }
.side { display:flex; flex-direction:column; gap:10px; max-width:430px; }
.big { font-size:42px; font-weight:800; letter-spacing:-1px; }
.mid { font-size:30px; font-weight:700; }
.pill { display:inline-block; font-size:26px; font-weight:700; padding:8px 20px;
        border-radius:999px; width:fit-content; }
.pill-warm { background:#ffdcb0; color:#000; }
.pill-cool { background:#cfe6ff; color:#000; }
.mut-light { font-size:27px; font-weight:600; color:#fff; opacity:.92; }
.dprow { flex:1; display:flex; gap:14px; }
.dp { flex:1; min-width:0; border-radius:24px; display:flex; flex-direction:column;
      align-items:center; justify-content:center; gap:7px; padding:12px 4px;
      border:var(--dp-border); }
.dp-dark { color:#fff; }
.dp-dark .dprain { color:#fff; }
.dplabel { font-size:20px; font-weight:800; letter-spacing:2px; }
.dplist { margin-top:46px; display:flex; flex-direction:column; gap:12px; }
.dprowline { display:flex; align-items:center; gap:16px; }
.dpchip { font-size:19px; font-weight:800; letter-spacing:1.5px; padding:8px 14px;
          border-radius:12px; width:76px; text-align:center; }
.dark-label { color:#000; }
.dptemp { font-size:35px; font-weight:800; }
.dprain { font-size:24px; font-weight:700; color:#0b3d66; }
.news { list-style:none; margin-top:50px; display:flex; flex-direction:column; gap:16px; }
.news li { font-size:29px; font-weight:700; line-height:1.3; white-space:nowrap;
           overflow:hidden; text-overflow:ellipsis; padding-left:34px; position:relative; }
.news li::before { content:''; position:absolute; left:2px; top:9px; width:15px;
                   height:15px; border-radius:var(--dot-rad); background:var(--dot-bg); }
.news.small li { font-size:25px; }
.sunwrap { margin:auto; }
.suntimes { font-size:29px; font-weight:800; margin-top:8px; }
.suncol { display:flex; flex-direction:column; gap:10px; align-items:flex-start; }
"""


CAL_CSS = """
.cal { width:1200px; height:1600px; display:flex; flex-direction:column; }
.calhero { background:var(--hero-bg); color:var(--hero-fg); padding:44px 60px;
           display:flex; align-items:flex-end; justify-content:space-between; }
.calhero .dow { font-size:86px; font-weight:800; letter-spacing:-2px; line-height:1; }
.calhero .sub { font-size:30px; font-weight:600; margin-top:12px; opacity:.94; }
.calhero .num { font-family:var(--fh); font-size:104px; font-weight:800;
                color:var(--hero-sub); line-height:.95; text-align:right; }
.calhero .mon { font-size:32px; font-weight:600; text-align:right; }
.callist { flex:1; display:flex; flex-direction:column; gap:14px; padding:34px 60px; }
.evrow { display:flex; align-items:flex-start; gap:26px; padding:18px 24px;
         border-radius:var(--rad); background:var(--card-bg); border:var(--card-border); }
.evrow.allday { background:#ffeeb8; }
.evtime { font-family:var(--fh); font-size:40px; font-weight:800; width:150px;
          flex:none; letter-spacing:-1px; }
.evchip { font-size:21px; font-weight:800; letter-spacing:2px; width:150px; flex:none;
          padding-top:10px; }
.evbody { min-width:0; flex:1; }
.evtitle { font-size:41px; font-weight:700; line-height:1.18;
           display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical;
           overflow:hidden; }
.evloc { font-size:26px; font-weight:600; color:#4a4a4a; margin-top:6px;
         white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.evend { font-size:24px; font-weight:600; color:#5a5a5a; margin-top:3px; }
.calempty { flex:1; display:flex; flex-direction:column; align-items:center;
            justify-content:center; gap:18px; text-align:center; padding:0 80px; }
.calempty .big { font-family:var(--fh); font-size:64px; font-weight:800; }
.calempty .small { font-size:32px; font-weight:600; color:#555; }
.calmore { font-size:27px; font-weight:700; color:#555; padding-left:24px; }

.weekwrap { flex:1; display:flex; flex-direction:column; gap:10px; padding:24px 44px 34px; }
.wday { flex:1; min-height:0; display:flex; align-items:center; gap:22px;
        padding:12px 22px; border-radius:26px; border:var(--card-border);
        background:var(--card-bg); }
.wday.today { background:var(--hero-bg); color:var(--hero-fg); border:none; }
.wday.weekend .wdnum { color:#c0392b; }
.wday.today .wdnum, .wday.today .wdname { color:var(--hero-fg); }
.wdcol { width:132px; flex:none; }
.wdname { font-size:25px; font-weight:800; letter-spacing:2px; text-transform:uppercase; }
.wdnum { font-family:var(--fh); font-size:52px; font-weight:800; line-height:1; }
.wdev { min-width:0; flex:1; display:flex; flex-direction:column; gap:5px; }
.wline { display:flex; gap:14px; align-items:baseline; font-size:29px; min-width:0; }
.wline b { font-weight:800; flex:none; width:104px; }
.wline span { font-weight:600; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.wnone { font-size:26px; font-weight:600; opacity:.5; }
.calerr { margin:auto; text-align:center; padding:0 90px; }
.calerr .big { font-family:var(--fh); font-size:52px; font-weight:800; }
.calerr .small { font-size:30px; font-weight:600; color:#555; margin-top:16px; line-height:1.4; }

/* The plaque is rendered alone on a white page and lifted off by bounding
   box, so the artwork underneath stays full-bleed. The keyline is what gives
   that box a hard edge to find. */
.plaquewrap { position:absolute; right:26px; bottom:26px; }
.plaque { background:#fff; border:3px solid #000; padding:14px 20px 15px;
          max-width:780px; text-align:right; }
.plaque .who { font-family:var(--fh); font-size:32px; font-weight:800; line-height:1.15;
               white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.plaque .what { font-size:26px; font-weight:600; margin-top:5px;
                white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
"""


def _theme_of(settings):
    return THEMES.get(settings.get("dash_style", "warm"), THEMES["warm"])


def _page(theme, extra_css, body):
    return (f'<!DOCTYPE html><html><head><meta charset="utf-8">'
            f'<style>{css_for(theme)}{extra_css}</style></head>'
            f'<body>{body}</body></html>')


def _cal_hero(left_big, left_sub, right_num, right_mon):
    right = ""
    if right_num:
        right = (f'<div><div class="num">{esc(right_num)}</div>'
                 f'<div class="mon">{esc(right_mon)}</div></div>')
    return (f'<div class="calhero"><div><div class="dow">{esc(left_big)}</div>'
            f'<div class="sub">{esc(left_sub)}</div></div>{right}</div>')


def _count_line(events):
    n = len(events)
    if not n:
        return "nothing on"
    return "1 thing today" if n == 1 else f"{n} things today"


def build_calendar_day(ctx, events, day):
    rows = []
    for ev in events[:9]:
        if ev["all_day"]:
            time_cell = '<div class="evchip">ALL DAY</div>'
        else:
            time_cell = f'<div class="evtime">{ev["start"].strftime("%H:%M")}</div>'
        loc = (f'<div class="evloc">{esc(ev["location"])}</div>'
               if ev.get("location") else "")
        until = ""
        if not ev["all_day"] and ev["end"] > ev["start"]:
            until = f'<div class="evend">until {ev["end"].strftime("%H:%M")}</div>'
        rows.append(f'<div class="evrow{" allday" if ev["all_day"] else ""}">{time_cell}'
                    f'<div class="evbody"><div class="evtitle">{esc(ev["title"])}</div>'
                    f'{loc}{until}</div></div>')
    if len(events) > 9:
        rows.append(f'<div class="calmore">+ {len(events) - 9} more</div>')
    body = ("".join(rows) if rows else
            '<div class="calempty"><div class="big">Nothing on today</div>'
            '<div class="small">a whole day, unclaimed</div></div>')
    return _page(ctx["_theme"], CAL_CSS,
                 f'<div class="cal">'
                 f'{_cal_hero(day.strftime("%A"), _count_line(events), day.strftime("%d"), day.strftime("%B"))}'
                 f'<div class="callist">{body}</div></div>')


def build_calendar_week(ctx, week, today):
    span = f'{week[0][0].strftime("%d")} – {week[6][0].strftime("%d %B")}'
    if week[0][0].month != week[6][0].month:
        span = f'{week[0][0].strftime("%d %b")} – {week[6][0].strftime("%d %b")}'
    total = sum(len(evs) for _, evs in week)
    rows = []
    for day, evs in week:
        lines = []
        for ev in evs[:3]:
            when = "all day" if ev["all_day"] else ev["start"].strftime("%H:%M")
            lines.append(f'<div class="wline"><b>{when}</b>'
                         f'<span>{esc(ev["title"])}</span></div>')
        if len(evs) > 3:
            lines.append(f'<div class="wline"><b></b><span>+ {len(evs) - 3} more</span></div>')
        # a free day stays blank: a faint placeholder just dithers into specks
        classes = "wday"
        if day == today:
            classes += " today"
        elif day.weekday() >= 5:
            classes += " weekend"
        rows.append(f'<div class="{classes}"><div class="wdcol">'
                    f'<div class="wdname">{day.strftime("%a")}</div>'
                    f'<div class="wdnum">{day.strftime("%d")}</div></div>'
                    f'<div class="wdev">{"".join(lines)}</div></div>')
    sub = "a clear week" if not total else (
        "1 thing this week" if total == 1 else f"{total} things this week")
    return _page(ctx["_theme"], CAL_CSS,
                 f'<div class="cal">{_cal_hero(span, sub, "", "")}'
                 f'<div class="weekwrap">{"".join(rows)}</div></div>')


def build_calendar_error(ctx, headline, detail):
    return _page(ctx["_theme"], CAL_CSS,
                 f'<div class="cal">{_cal_hero("Calendar", "", "", "")}'
                 f'<div class="calerr"><div class="big">{esc(headline)}</div>'
                 f'<div class="small">{esc(detail)}</div></div></div>')


def render_calendar(ctx, view, payload, error=None):
    """view: 'day' | 'week'. payload: events list, or week [(date, events)]."""
    ctx["_theme"] = _theme_of(ctx["settings"])
    if error:
        html = build_calendar_error(ctx, "Calendar not connected", error)
    elif view == "week":
        html = build_calendar_week(ctx, payload, ctx["today"])
    else:
        html = build_calendar_day(ctx, payload, ctx["today"])
    return _snap_neutrals(_shoot(html))


BDAY_CSS = """
.bday { position:relative; width:1200px; height:1600px; background:#fff; overflow:hidden; }
.bday svg { position:absolute; }
.btext { position:absolute; left:0; right:0; top:610px; text-align:center; }
.bhello { font-family:var(--fb); font-size:56px; font-weight:700; letter-spacing:8px;
          text-transform:uppercase; }
.bname { font-family:var(--fh); font-size:230px; line-height:1.02; color:#ff0000;
         letter-spacing:-4px; margin-top:10px; }
.bline { font-family:var(--fb); font-size:40px; font-weight:600; margin-top:34px; }
.bdate { display:inline-block; font-family:var(--fb); font-size:30px; font-weight:700;
         letter-spacing:3px; margin-top:30px; padding:12px 34px; border-radius:999px;
         background:#ffee00; border:3px solid #000; }
.bconf { position:absolute; border-radius:3px; }
"""


def render_birthday(ctx):
    """Full-screen greeting: bunting, balloons, a cake, and the name huge.

    Pure ink colors throughout — the panel renders them solid, no dither
    noise anywhere on the page.
    """
    import math as m
    import random
    ctx["_theme"] = THEMES["chill"]      # Caprasimo, whatever the dash style
    owner = (ctx["settings"].get("owner") or "").strip() or "to you"
    inks = ["#ff0000", "#ffee00", "#0000ff", "#00cc00"]

    # bunting: two swags of flags hanging across the top
    flags = []
    for x0, x1, sag, n, ph in ((-30, 640, 120, 7, 0), (560, 1230, 120, 7, 2)):
        for i in range(n):
            t = i / (n - 1)
            x = x0 + (x1 - x0) * t
            y = 36 + sag * m.sin(m.pi * t)
            flags.append(f'<polygon points="{x-34:.0f},{y:.0f} {x+34:.0f},{y:.0f} '
                         f'{x:.0f},{y+74:.0f}" fill="{inks[(i+ph) % 4]}" '
                         f'stroke="#000" stroke-width="3"/>')
    rope = ('<path d="M -30 36 Q 305 200 640 36" stroke="#000" stroke-width="4" fill="none"/>'
            '<path d="M 560 36 Q 895 200 1230 36" stroke="#000" stroke-width="4" fill="none"/>')
    bunting = (f'<svg style="left:0;top:0" width="1200" height="300">{rope}'
               f'{"".join(flags)}</svg>')

    # balloons: a cluster each side, strings curling inward
    def balloon(cx, cy, r, color):
        return (f'<path d="M {cx} {cy+r} Q {cx-18} {cy+r+70} {cx+14} {cy+r+150}" '
                f'stroke="#000" stroke-width="3.5" fill="none"/>'
                f'<ellipse cx="{cx}" cy="{cy}" rx="{r*0.82:.0f}" ry="{r}" fill="{color}" '
                f'stroke="#000" stroke-width="4"/>'
                f'<ellipse cx="{cx-r*0.3:.0f}" cy="{cy-r*0.35:.0f}" rx="{r*0.2:.0f}" '
                f'ry="{r*0.3:.0f}" fill="#fff" opacity="0.85"/>'
                f'<polygon points="{cx-11},{cy+r} {cx+11},{cy+r} {cx},{cy+r+16}" fill="{color}" '
                f'stroke="#000" stroke-width="3"/>')
    balloons = (f'<svg style="left:0;top:230px" width="1200" height="620">'
                + balloon(150, 180, 105, "#ff0000") + balloon(310, 130, 88, "#ffee00")
                + balloon(235, 330, 76, "#00cc00")
                + balloon(1045, 180, 105, "#0000ff") + balloon(895, 130, 88, "#00cc00")
                + balloon(965, 330, 76, "#ff0000") + '</svg>')

    # the cake
    cake = '''<svg style="left:390px;top:1180px" width="420" height="330">
      <ellipse cx="210" cy="300" rx="200" ry="24" fill="#fff" stroke="#000" stroke-width="4"/>
      <rect x="70" y="200" width="280" height="96" rx="10" fill="#ffee00" stroke="#000" stroke-width="4"/>
      <path d="M 70 210 q 17 30 35 0 q 17 30 35 0 q 17 30 35 0 q 17 30 35 0 q 17 30 35 0 q 17 30 35 0 q 17 30 35 0 q 17 30 35 0" fill="#ff0000" stroke="#000" stroke-width="3.5"/>
      <rect x="120" y="120" width="180" height="76" rx="9" fill="#ff0000" stroke="#000" stroke-width="4"/>
      <path d="M 120 130 q 15 26 30 0 q 15 26 30 0 q 15 26 30 0 q 15 26 30 0 q 15 26 30 0 q 15 26 30 0" fill="#fff" stroke="#000" stroke-width="3.5"/>
      <g stroke="#000" stroke-width="3.5">
        <rect x="152" y="62" width="14" height="58" fill="#0000ff"/>
        <rect x="203" y="48" width="14" height="72" fill="#fff"/>
        <rect x="254" y="62" width="14" height="58" fill="#00cc00"/>
      </g>
      <g fill="#ffee00" stroke="#000" stroke-width="3">
        <ellipse cx="159" cy="44" rx="9" ry="15"/>
        <ellipse cx="210" cy="30" rx="9" ry="15"/>
        <ellipse cx="261" cy="44" rx="9" ry="15"/>
      </g></svg>'''

    # confetti, seeded so the frame is identical every rebuild
    rng = random.Random(1508)
    conf = []
    for _ in range(46):
        x, y = rng.randint(10, 1170), rng.choice(
            [rng.randint(240, 590), rng.randint(1050, 1560)])
        w, h = rng.randint(10, 22), rng.randint(8, 14)
        conf.append(f'<div class="bconf" style="left:{x}px;top:{y}px;width:{w}px;'
                    f'height:{h}px;background:{rng.choice(inks)};'
                    f'transform:rotate({rng.randint(0, 179)}deg)"></div>')

    now = (ctx.get("date") or datetime.date.today()).strftime("%d %B")
    body = (f'<div class="bday">{bunting}{balloons}{cake}{"".join(conf)}'
            f'<div class="btext"><div class="bhello">Happy birthday</div>'
            f'<div class="bname">{esc(owner)}!</div>'
            f'<div class="bline">hip hip hooray — today is all yours</div>'
            f'<div class="bdate">{now.upper()}</div></div></div>')
    return _snap_neutrals(_shoot(_page(ctx["_theme"], BDAY_CSS, body)))


def _content_bbox(img):
    """Box around everything that isn't the white page."""
    from PIL import ImageChops
    white = Image.new("RGB", img.size, (255, 255, 255))
    return ImageChops.difference(img, white).convert("L").point(
        lambda v: 255 if v > 8 else 0).getbbox()


def render_art_label(ctx, meta):
    """The corner plaque, alone on a white page.

    Returns (page, bbox) so the caller can lift just the plaque and set it on
    top of a full-bleed artwork — the picture never goes through Chromium or
    the neutral-snap, which would flatten a monochrome etching to two tones.
    """
    ctx["_theme"] = _theme_of(ctx["settings"])
    who = " · ".join(b for b in (meta.get("artist"), meta.get("date")) if b)
    body = (f'<div class="plaquewrap"><div class="plaque">'
            f'<div class="who">{esc(who)}</div>'
            f'<div class="what">{esc(meta["title"])}</div></div></div>')
    page = _snap_neutrals(_shoot(_page(ctx["_theme"], CAL_CSS, body)))
    return page, _content_bbox(page)


def _shoot(html):
    """HTML string -> 1200x1600 PIL image, via headless Chromium."""
    with tempfile.TemporaryDirectory() as td:
        hp = os.path.join(td, "page.html")
        pp = os.path.join(td, "page.png")
        with open(hp, "w", encoding="utf-8") as f:
            f.write(html)
        subprocess.run([sys.executable, os.path.join(APP_DIR, "render_html.py"), hp, pp],
                       check=True, timeout=60,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return Image.open(pp).convert("RGB")


def build_html(ctx, conf):
    _uid[0] = 0
    theme = THEMES.get(ctx["settings"].get("dash_style", "warm"), THEMES["warm"])
    ctx["_theme"] = theme
    cells = []
    for w in conf:
        t = w.get("type")
        if t not in BUILDERS:
            continue
        banner = w.get("size") == "banner"
        try:
            inner = BUILDERS[t](ctx, banner)
        except Exception:
            inner = '<div class="card center-col"><div class="mid">—</div></div>'
        cells.append(f'<div class="{"banner" if banner else "cell"}">{inner}</div>')
    return (f'<!DOCTYPE html><html><head><meta charset="utf-8"><style>{css_for(theme)}</style>'
            f'</head><body><div class="grid">{"".join(cells)}</div></body></html>')


def render_access(url, title="Send to this frame",
                  sub="drawings and photos, from your phone", action="scan to open"):
    """Full-screen 'scan to connect' page with a QR of the given link."""
    import base64
    import html as _html
    title, sub, action = (_html.escape(t) for t in (title, sub, action))
    import io

    import qrcode
    qr = qrcode.make(url, box_size=18, border=2)
    buf = io.BytesIO()
    qr.save(buf, "PNG")
    b64 = base64.b64encode(buf.getvalue()).decode()
    html = (f'<!DOCTYPE html><html><head><meta charset="utf-8"><style>{CSS}'
            '.access { height:1600px; display:flex; flex-direction:column; }'
            '.ahero { background:linear-gradient(115deg,#ff2200 0%,#ff7a00 60%,#ffb300 100%);'
            '  color:#fff; padding:70px 60px; }'
            '.ahero h1 { font-size:84px; font-weight:800; letter-spacing:-2px; }'
            '.ahero p { font-size:36px; font-weight:600; margin-top:10px; }'
            '.abody { flex:1; display:flex; flex-direction:column; align-items:center;'
            '  justify-content:center; gap:36px; }'
            '.abody img { width:760px; height:760px; image-rendering:pixelated; }'
            '.abig { font-size:44px; font-weight:800; }'
            '.amut { font-size:28px; font-weight:600; word-break:break-all;'
            '  max-width:1000px; text-align:center; }'
            '</style></head><body><div class="access">'
            f'<div class="ahero"><h1>{title}</h1>'
            f'<p>{sub}</p></div>'
            '<div class="abody">'
            f'<img src="data:image/png;base64,{b64}">'
            f'<div class="abig">{action}</div>'
            f'<div class="amut">{url}</div>'
            '</div></div></body></html>')
    return _snap_neutrals(_shoot(html))


def render_frame(ctx, conf):
    """Returns a 1200x1600 PIL image, or raises if Chromium isn't available."""
    return _snap_neutrals(_shoot(build_html(ctx, conf)))


def _snap_neutrals(img, chroma=26, threshold=150):
    """Push near-gray pixels to pure black/white before dithering.

    Text antialiasing and gray hairlines would otherwise dither into colored
    speckle on the 6-ink panel; colored gradients pass through untouched."""
    from PIL import ImageChops
    r, g, b = img.split()
    maxc = ImageChops.lighter(ImageChops.lighter(r, g), b)
    minc = ImageChops.darker(ImageChops.darker(r, g), b)
    neutral = ImageChops.subtract(maxc, minc).point(
        lambda v: 255 if v < chroma else 0)
    bw = img.convert("L").point(lambda v: 0 if v < threshold else 255)
    return Image.composite(Image.merge("RGB", (bw, bw, bw)), img, neutral)
