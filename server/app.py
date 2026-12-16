"""Gift-frame backend: serves native panel frames to the EE02 device and a
small web UI to send messages / upload photos.

Run:  uvicorn app:app --host 0.0.0.0 --port 8080
Config: environment variables, see config.py (GIFT_TOKEN is required).
Auth: web UI: /?token=..., device sends X-Token header.
"""
import base64
import datetime
import os
import re

from fastapi import FastAPI, File, Header, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response

import config
import modes
import render

TOKEN = config.TOKEN
app = FastAPI(title="eink-gift-frame")

STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")

LOGIN_PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Gift Frame</title>
<meta name="theme-color" content="#f5ead8">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Crect width='64' height='64' rx='15' fill='%23c67139'/%3E%3Crect x='17' y='11' width='30' height='42' rx='7' fill='none' stroke='%23f5ead8' stroke-width='5'/%3E%3Cpath d='M32 40 24.5 32.5A5.3 5.3 0 0 1 32 25a5.3 5.3 0 0 1 7.5 7.5z' fill='%23f5ead8'/%3E%3C/svg%3E">
<style>
@import url('https://fonts.googleapis.com/css2?family=Caprasimo&family=Figtree:wght@400;600&display=swap');
*{box-sizing:border-box}
body{margin:0;min-height:100vh;display:grid;place-items:center;padding:22px;background:#f5ead8;
color:#201e1d;font-family:"Figtree",system-ui,sans-serif}
.card{width:min(380px,100%);background:#f9f4ed;border:1px solid rgba(32,30,29,.16);border-radius:28px;
padding:30px 26px;text-align:center;box-shadow:0 12px 32px rgba(46,43,37,.18)}
.logo{width:64px;height:64px;margin:0 auto 14px;display:block}
h1{font-family:"Caprasimo",system-ui,sans-serif;font-weight:400;font-size:27px;margin:0 0 6px}
p{margin:0 0 18px;color:#645c50;font-size:14.5px}
input{width:100%;font:inherit;font-size:16px;padding:13px 18px;border-radius:999px;
border:1px solid rgba(32,30,29,.2);background:#fff;text-align:center}
input:focus{outline:3px solid #f6a06b;outline-offset:1px}
button{width:100%;margin-top:12px;padding:14px;border:0;border-radius:999px;background:#c67139;
color:#f5ead8;font-family:"Caprasimo",system-ui,sans-serif;font-size:16px;cursor:pointer}
button:hover{background:#b2622d}
</style></head><body><form class="card" onsubmit="location.href='/?token='+encodeURIComponent(document.getElementById('t').value.trim());return false">
<img class="logo" alt="" src="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Crect width='64' height='64' rx='15' fill='%23c67139'/%3E%3Crect x='17' y='11' width='30' height='42' rx='7' fill='none' stroke='%23f5ead8' stroke-width='5'/%3E%3Cpath d='M32 40 24.5 32.5A5.3 5.3 0 0 1 32 25a5.3 5.3 0 0 1 7.5 7.5z' fill='%23f5ead8'/%3E%3C/svg%3E">
<h1>Gift Frame</h1><p>Enter the access code to open this frame.</p>
<input id="t" placeholder="access code" autocomplete="off" autocapitalize="off" autofocus>
<button>Open</button>
</form></body></html>"""


def check(token):
    if token != TOKEN:
        raise HTTPException(401, "bad token")


@app.get("/", response_class=HTMLResponse)
def index(token: str = Query("")):
    if token != TOKEN:
        return LOGIN_PAGE
    with open(os.path.join(STATIC_DIR, "index.html"), encoding="utf-8") as f:
        return f.read()


@app.get("/apple-touch-icon.png")
def touch_icon():
    """Home-screen icon (public, no data exposed): the header logo, a frame
    with a heart, on the chosen accent colour."""
    from PIL import Image, ImageDraw
    import io
    key = modes.get_settings().get("accent")
    accent = modes.ACCENTS.get(key, modes.ACCENTS["terracotta"])[1]
    k = 720 / 64                                   # draw at 4x, then shrink
    img = Image.new("RGB", (720, 720), accent)
    d = ImageDraw.Draw(img)
    cream = (245, 234, 216)
    P = lambda *v: [x * k for x in v]
    d.rounded_rectangle(P(14.5, 8.5, 49.5, 55.5), radius=9.5 * k, outline=cream, width=round(5 * k))
    d.polygon(P(24.5, 32.5, 32, 25, 39.5, 32.5, 32, 40), fill=cream)
    for cx in (28.25, 35.75):
        d.ellipse(P(cx - 5.3, 28.75 - 5.3, cx + 5.3, 28.75 + 5.3), fill=cream)
    buf = io.BytesIO()
    img.resize((180, 180), Image.LANCZOS).save(buf, "PNG")
    return Response(content=buf.getvalue(), media_type="image/png",
                    headers={"Cache-Control": "public, max-age=3600"})


# frames are expensive (Chromium render + dither); cache by content version
_frame_cache = {}


def build_mode(mode):
    v = modes.content_version(mode)
    c = _frame_cache.get(mode)
    if c and c["v"] == v:
        return c
    q = render.dither(modes.BUILDERS[mode]())
    data = render.pack_quantized(q)
    c = {"v": v, "data": data, "etag": render.frame_etag(data),
         "png": render.preview_jpeg(q)}
    _frame_cache[mode] = c
    return c


# ---------------- device API ----------------

@app.get("/api/frame/{mode}")
def frame(mode: str, request: Request,
          nav: str = Query(None),
          x_token: str = Header(""),
          x_device: str = Header("")):
    check(x_token or request.query_params.get("token", ""))
    if mode not in modes.BUILDERS:
        raise HTTPException(404, f"unknown mode {mode}")
    if mode == "birthday" and not x_device:
        raise HTTPException(404)   # the card is for the frame's eyes only

    if x_device and modes.birthday_checkin():
        bump()

    # a freshly sent message overrides whatever mode the device is in
    state = modes.get_state()
    effective = mode
    override = state.get("pending_override")
    if (x_device and override in modes.BUILDERS and override != mode
            and mode != "access"):  # the access QR page is never hijacked
        effective = override

    if effective == "photo" and nav in ("next", "prev"):
        if modes.get_settings().get("art_mode"):
            modes.set_art_stale()          # the button means "show me another"
            modes.current_art(rotate=True)
        else:
            modes.advance_photo(1 if nav == "next" else -1)

    c = build_mode(effective)
    updates = {"last_seen": datetime.datetime.now().isoformat(timespec="seconds"),
               "mode": effective}
    if x_device and override == effective:
        updates["pending_override"] = None  # delivered
    modes.set_state(**updates)

    headers = {"ETag": c["etag"], "X-Active-Mode": effective}
    if request.headers.get("if-none-match") == c["etag"]:
        return Response(status_code=304, headers=headers)
    headers["X-Frame-Size"] = str(len(c["data"]))
    return Response(content=c["data"], media_type="application/octet-stream",
                    headers=headers)


@app.get("/api/preview/{mode}.png")
def preview(mode: str, token: str = Query("")):
    check(token)
    # birthday is deliberately absent: the card must never appear on the
    # website, only on the glass — and only on the day
    if mode not in modes.BUILDERS or mode == "birthday":
        raise HTTPException(404)
    return Response(content=build_mode(mode)["png"], media_type="image/jpeg")


@app.get("/api/status")
def status(token: str = Query("")):
    check(token)
    return {**modes.get_state(), "photos": modes.list_photos()}


# ---------------- firmware (over-the-air update) ----------------
# Builds are files placed on the server by its admin: frame-<N>.bin plus
# frame-<N>.sig (see tools/ota.py). There is deliberately no upload endpoint:
# the web-app token is shared with everyone near the frame.

def _latest_firmware():
    best = None
    try:
        names = os.listdir(config.FIRMWARE_DIR)
    except OSError:
        return None
    for name in names:
        m = re.fullmatch(r"frame-(\d+)\.bin", name)
        if not m:
            continue
        n = int(m.group(1))
        sig_path = os.path.join(config.FIRMWARE_DIR, f"frame-{n}.sig")
        if os.path.exists(sig_path) and (best is None or n > best[0]):
            best = (n, os.path.join(config.FIRMWARE_DIR, name), sig_path)
    return best


@app.get("/api/firmware")
def firmware_info(request: Request, x_token: str = Header(""), x_fw: str = Header("")):
    check(x_token or request.query_params.get("token", ""))
    if x_fw.isdigit():
        if modes.get_state().get("fw_version") != int(x_fw):
            modes.set_state(fw_version=int(x_fw))
    fw = _latest_firmware()
    if not fw:
        return {"version": "0", "size": "0", "sig": ""}
    n, bin_path, sig_path = fw
    with open(sig_path, encoding="ascii") as f:
        sig = f.read().strip()
    return {"version": str(n), "size": str(os.path.getsize(bin_path)), "sig": sig}


@app.get("/api/firmware/bin")
def firmware_bin(request: Request, v: int = Query(0), x_token: str = Header("")):
    check(x_token or request.query_params.get("token", ""))
    fw = _latest_firmware()
    if not fw or fw[0] != v:
        raise HTTPException(404, "no such firmware build")
    return FileResponse(fw[1], media_type="application/octet-stream")


# ---------------- web UI API ----------------

@app.post("/api/message")
async def post_message(request: Request, token: str = Query("")):
    check(token)
    body = await request.json()
    text = (body.get("text") or "").strip()
    doodle = None
    composed = None
    if body.get("doodle"):
        doodle = base64.b64decode(body["doodle"].split(",", 1)[-1])
    if body.get("composed"):
        composed = base64.b64decode(body["composed"].split(",", 1)[-1])
    if not text and not doodle and not composed:
        raise HTTPException(400, "empty message")
    modes.set_message(text, doodle, composed)
    modes.set_state(pending_override="message")  # device shows it on next wake
    bump()
    return {"ok": True}


@app.post("/api/photos")
async def upload_photo(file: UploadFile = File(...), token: str = Query("")):
    check(token)
    blob = await file.read()
    if len(blob) > 25 * 1024 * 1024:
        raise HTTPException(413, "file too large")
    try:
        name = modes.add_photo(file.filename or "photo.jpg", blob)
    except Exception:
        raise HTTPException(400, "not a valid image")
    photos = modes.list_photos()
    modes.set_state(photo_index=photos.index(name))
    bump()
    return {"ok": True, "name": name}


@app.post("/api/photos/select")
async def select_photo(request: Request, token: str = Query("")):
    check(token)
    import time as _t
    body = await request.json()
    photos = modes.list_photos()
    name = body.get("name")
    if name not in photos:
        raise HTTPException(404, "photo not found")
    modes.set_state(photo_index=photos.index(name), last_rotate=_t.time())
    bump()
    return {"ok": True}


@app.get("/api/photos/{name}")
def get_photo(name: str, token: str = Query("")):
    check(token)
    path = os.path.join(modes.PHOTOS_DIR, os.path.basename(name))
    if not os.path.exists(path):
        raise HTTPException(404)
    return FileResponse(path)


@app.delete("/api/photos/{name}")
def remove_photo(name: str, token: str = Query("")):
    check(token)
    modes.delete_photo(name)
    bump()
    return {"ok": True}


# generation counter: bumped whenever content changes server-side, so pending
# long-polls can recheck immediately instead of waiting for their 5 s tick
_gen = 0


def bump():
    global _gen
    _gen += 1


@app.get("/api/wait/{mode}")
async def wait_ep(mode: str, request: Request, ver: str = Query(""),
                  x_token: str = Header("")):
    """Long-poll: answers as soon as the mode's content differs from `ver`
    (or a message override is pending), else after ~25 s with the current
    version. The device re-calls immediately, so changes push in ~1 s."""
    import asyncio
    import time as _t
    check(x_token or request.query_params.get("token", ""))
    if mode not in modes.BUILDERS:
        raise HTTPException(404, f"unknown mode {mode}")
    # an empty ver is the boot signature: the device's RAM is cleared, so its
    # first poll has no version to compare against
    if request.headers.get("x-device") and modes.birthday_checkin(fresh_boot=not ver):
        bump()
    modes.set_state(last_seen=datetime.datetime.now().isoformat(timespec="seconds"),
                    mode=mode)
    start = _t.monotonic()
    seen_gen = -1
    last_check = -999.0
    v = ver
    while _t.monotonic() - start < 25:
        if _gen != seen_gen or _t.monotonic() - last_check >= 5:
            seen_gen = _gen
            last_check = _t.monotonic()
            v = await asyncio.to_thread(modes.content_version, mode)
            ov = modes.get_state().get("pending_override")
            if ov == mode and request.headers.get("x-device"):
                modes.set_state(pending_override=None)  # already showing it
                ov = None
            if (ov in modes.BUILDERS and ov != mode) or v != ver or not ver:
                return {"version": v, "override": ov}
        await asyncio.sleep(0.25)
    return {"version": v, "override": None}


@app.get("/api/version/{mode}")
def version_ep(mode: str, request: Request, x_token: str = Header("")):
    """Tiny poll target for the always-on device: content version + any
    pending message override. Never renders a frame, never clears overrides."""
    check(x_token or request.query_params.get("token", ""))
    if mode not in modes.BUILDERS:
        raise HTTPException(404, f"unknown mode {mode}")
    if request.headers.get("x-device") and modes.birthday_checkin():
        bump()
    state = modes.get_state()
    modes.set_state(last_seen=datetime.datetime.now().isoformat(timespec="seconds"),
                    mode=mode)
    ov = state.get("pending_override")
    if ov == mode and request.headers.get("x-device"):
        modes.set_state(pending_override=None)  # already showing it
        ov = None
    return {"version": modes.content_version(mode), "override": ov}


@app.post("/api/setmode")
async def set_mode(request: Request, token: str = Query("")):
    """Remotely switch the frame's mode (same override channel messages use)."""
    check(token)
    body = await request.json()
    mode = body.get("mode")
    if mode not in modes.BUILDERS or mode == "birthday":
        raise HTTPException(400, f"unknown mode {mode}")
    modes.set_state(pending_override=mode)
    bump()
    return {"ok": True, "mode": mode}


# ---------------- settings ----------------

@app.get("/api/settings")
def get_settings(token: str = Query("")):
    check(token)
    # birthday_today is computed, never stored — the POST whitelist below
    # can't accidentally persist it
    accents = [{"key": k, "name": v[0], "accent": v[1], "accent2": v[2]}
               for k, v in modes.ACCENTS.items()]
    return {**modes.get_settings(), "birthday_today": modes.birthday_today(),
            "accents": accents}


@app.post("/api/settings")
async def post_settings(request: Request, token: str = Query("")):
    check(token)
    body = await request.json()
    st = modes.get_settings()
    if body.get("city") and body["city"] != st["city"]:
        import weather
        hit = weather.geocode(body["city"])
        if not hit:
            raise HTTPException(400, f"city '{body['city']}' not found")
        st.update(city=hit["name"], country=hit["country"],
                  lat=hit["lat"], lon=hit["lon"])
    if "ics_url" in body:
        import calendar_src as cs
        try:
            st["ics_url"] = cs.normalize_url(body["ics_url"])
        except cs.CalendarError as e:
            raise HTTPException(400, str(e))
    if body.get("cal_view") in ("day", "week"):
        st["cal_view"] = body["cal_view"]
    if "photo_rotate" in body:
        st["photo_rotate"] = bool(body["photo_rotate"])
    if "photo_interval_min" in body:
        st["photo_interval_min"] = max(1, int(body["photo_interval_min"]))
    if "art_mode" in body:
        st["art_mode"] = bool(body["art_mode"])
    if "art_interval_min" in body:
        st["art_interval_min"] = max(5, int(body["art_interval_min"]))
    if body.get("art_kind") in ("painting", "drawing", "print"):
        st["art_kind"] = body["art_kind"]
    if "birthday" in body:
        import re as _re
        b = str(body["birthday"]).strip()
        if b and not _re.fullmatch(r"\d{2}-\d{2}", b):
            raise HTTPException(400, "birthday should look like 08-15 (or be empty)")
        st["birthday"] = b
    if "tagline" in body:
        st["tagline"] = str(body["tagline"]).strip()[:60]
    if body.get("accent") in modes.ACCENTS:
        st["accent"] = body["accent"]
    if "owner" in body:
        st["owner"] = str(body["owner"]).strip()[:40]
    if body.get("dash_style") in ("warm", "technical", "chill"):
        st["dash_style"] = body["dash_style"]
    if "widgets" in body:
        import widgets as wg
        st["widgets"] = [
            {"type": w["type"], "size": w.get("size", "tile")}
            for w in body["widgets"]
            if isinstance(w, dict) and w.get("type") in wg.WIDGET_NAMES
        ]
    modes.save_settings(st)
    bump()
    return st


# ---------------- calendar ----------------

@app.get("/api/calendar/info")
def calendar_info(token: str = Query("")):
    """What the web UI shows: connection state and the next thing coming up."""
    check(token)
    import apple_cal
    import calendar_src as cs
    st = modes.get_settings()
    src = cs.source()
    out = {"connected": bool(src), "source": src or "",
           "url": (st.get("ics_url") or "").strip(),
           "account": apple_cal.account(), "chosen": apple_cal.selected(),
           "view": st.get("cal_view", "day"),
           "name": "", "count": 0, "next": None, "error": None}
    if src:
        out.update({k: v for k, v in cs.summary().items() if k != "ok"})
    return out


@app.post("/api/calendar/apple/connect")
async def apple_connect(request: Request, token: str = Query("")):
    """Sign in with an Apple ID + app-specific password and list the calendars.

    Credentials are only stored once Apple has accepted them, so a typo can't
    leave a broken login on disk.
    """
    check(token)
    import apple_cal
    body = await request.json()
    user = (body.get("user") or "").strip()
    password = (body.get("password") or "").strip()
    if not user or not password:
        raise HTTPException(400, "Apple ID and app-specific password are both needed")
    try:
        cals = apple_cal.list_calendars({"user": user, "password": password})
    except apple_cal.CalDAVError as e:
        raise HTTPException(400, str(e))
    keep = [c["id"] for c in cals if c["id"] in set(apple_cal.selected())]
    apple_cal.save(user, password, keep)
    bump()
    return {"ok": True, "account": user, "calendars": cals, "chosen": keep}


@app.post("/api/calendar/apple/select")
async def apple_select(request: Request, token: str = Query("")):
    """Which of the account's calendars belong on the frame ([] = all)."""
    check(token)
    import apple_cal
    import calendar_src as cs
    body = await request.json()
    try:
        apple_cal.set_calendars(body.get("ids") or [])
    except apple_cal.CalDAVError as e:
        raise HTTPException(400, str(e))
    cs._dav_cache.clear()
    bump()
    return {"ok": True, "chosen": apple_cal.selected()}


@app.get("/api/calendar/apple/calendars")
def apple_calendars(token: str = Query("")):
    check(token)
    import apple_cal
    if not apple_cal.configured():
        return {"calendars": [], "chosen": [], "account": ""}
    try:
        cals = apple_cal.list_calendars()
    except apple_cal.CalDAVError as e:
        raise HTTPException(400, str(e))
    return {"calendars": cals, "chosen": apple_cal.selected(),
            "account": apple_cal.account()}


@app.post("/api/calendar/apple/disconnect")
def apple_disconnect(token: str = Query("")):
    check(token)
    import apple_cal
    import calendar_src as cs
    apple_cal.forget()
    cs._dav_cache.clear()
    bump()
    return {"ok": True}


@app.post("/api/calendar/refresh")
def calendar_refresh(token: str = Query("")):
    """Drop every cached copy so the next read goes back to the source."""
    check(token)
    import calendar_src as cs
    cs._cache.clear()
    cs._ev_cache.clear()
    cs._dav_cache.clear()
    bump()
    return {"ok": True}


@app.post("/api/calendar/test")
async def calendar_test(request: Request, token: str = Query("")):
    """Check a pasted link before saving it, so the sheet can say what it found."""
    check(token)
    import calendar_src as cs
    body = await request.json()
    try:
        return cs.probe(body.get("url") or "")
    except cs.CalendarError as e:
        raise HTTPException(400, str(e))


# ---------------- art mode ----------------

@app.get("/api/art/info")
def art_info(token: str = Query("")):
    check(token)
    st = modes.get_settings()
    state = modes.art_state()
    return {"on": bool(st.get("art_mode")),
            "interval_min": st.get("art_interval_min", 60),
            "kind": st.get("art_kind", "painting"),
            "picked_at": state.get("picked_at"),
            "art": state.get("meta"), "error": state.get("error")}


@app.post("/api/art/next")
def art_next(token: str = Query("")):
    """Swap in another artwork right now, without waiting for the hour."""
    check(token)
    modes.set_art_stale()
    meta, err = modes.current_art(rotate=True)
    if not meta:
        raise HTTPException(502, err or "couldn't reach the museum")
    bump()
    return {"ok": True, "art": meta, "error": err}


@app.get("/api/art/image.jpg")
def art_image(token: str = Query("")):
    check(token)
    if not os.path.exists(modes.ART_IMG):
        raise HTTPException(404)
    return FileResponse(modes.ART_IMG)


# ---------------- spotify management ----------------

@app.get("/api/spotify/info")
def spotify_info(token: str = Query("")):
    check(token)
    import spotify as sp
    out = {"configured": sp.configured(), "connected": sp.connected(),
           "account": None, "login_url": "/spotify/login?token=" + TOKEN}
    if sp.connected():
        try:
            out["account"] = sp.profile()["name"]
        except Exception:
            out["account"] = "(couldn't read profile)"
    return out


@app.post("/api/spotify/disconnect")
def spotify_disconnect(token: str = Query("")):
    check(token)
    import spotify as sp
    sp.disconnect()
    if os.path.exists(modes.LAST_TRACK_FILE):
        os.remove(modes.LAST_TRACK_FILE)
    bump()
    return {"ok": True}


# ---------------- spotify oauth ----------------

@app.get("/spotify/login")
def spotify_login(token: str = Query("")):
    check(token)
    import spotify as sp
    if not sp.configured():
        raise HTTPException(500, "Set SPOTIFY_CLIENT_ID / SPOTIFY_CLIENT_SECRET first")
    from fastapi.responses import RedirectResponse
    return RedirectResponse(sp.login_url(state=TOKEN))


@app.get("/spotify/callback")
def spotify_callback(code: str = Query(None), state: str = Query(""),
                     error: str = Query(None)):
    check(state)  # OAuth state doubles as our auth token
    if error or not code:
        return HTMLResponse(f"<h2>Spotify login failed: {error}</h2>")
    import spotify as sp
    sp.exchange_code(code)
    bump()
    return HTMLResponse("<h2>Spotify connected! You can close this tab.</h2>"
                        "<p>The frame will show the music on its next check.</p>")
