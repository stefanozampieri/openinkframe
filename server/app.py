"""Gift-frame backend: serves native panel frames to the EE02 device and a
small web UI to send messages / upload photos.

Run:  uvicorn app:app --host 0.0.0.0 --port 8080
Config: environment variables, see config.py (GIFT_TOKEN is required).
Auth: see auth.py. Owner password or family invite (session cookie),
API key for scripts, X-Token header for the frame.
"""
import base64
import datetime
import os
import re

from fastapi import FastAPI, File, Header, HTTPException, Query, Request, UploadFile
from fastapi.responses import (FileResponse, HTMLResponse, JSONResponse,
                               RedirectResponse, Response)

import auth
import config
import modes
import render

BASE = config.BASE_PATH      # "" or e.g. "/mom" when served under a path
app = FastAPI(title="eink-gift-frame")

STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")

CARD_PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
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
.err{color:#a3341f;font-size:14px;min-height:20px;margin:10px 0 0}
input+input{margin-top:10px}
.small{font-size:13px;margin:16px 0 0}
</style></head><body><form class="card" id="f">
<img class="logo" alt="" src="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Crect width='64' height='64' rx='15' fill='%23c67139'/%3E%3Crect x='17' y='11' width='30' height='42' rx='7' fill='none' stroke='%23f5ead8' stroke-width='5'/%3E%3Cpath d='M32 40 24.5 32.5A5.3 5.3 0 0 1 32 25a5.3 5.3 0 0 1 7.5 7.5z' fill='%23f5ead8'/%3E%3C/svg%3E">
__BODY__
<p class="err" id="err"></p>
</form><script>
const BASE = "__BASE__";
__SCRIPT__
</script></body></html>"""


_POST_JS = """
async function post(path, body) {
  const r = await fetch(BASE + path, { method: 'POST',
    headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  if (r.ok) { location.href = BASE + '/'; return; }
  let m = 'Something went wrong';
  try { m = (await r.json()).detail || m; } catch (e) {}
  document.getElementById('err').textContent = m;
}
"""


def card_page(body, script):
    return (CARD_PAGE.replace("__BODY__", body).replace("__BASE__", BASE)
            .replace("__SCRIPT__", _POST_JS + script))


def login_page():
    if not auth.has_owner():
        return card_page(
            "<h1>Gift Frame</h1><p>This frame has no owner yet. Hold a button on "
            "the frame for two seconds and scan the code it shows.</p>", "")
    return card_page(
        '<h1>Gift Frame</h1><p>Enter the owner password.</p>'
        '<input id="p" type="password" placeholder="password" '
        'autocomplete="current-password" autofocus><button>Open</button>'
        '<p class="small">Family member? Ask the owner for the invite link, '
        'or scan the code on the frame (hold a button for two seconds).</p>',
        "document.getElementById('f').onsubmit = (e) => { e.preventDefault();"
        " post('/api/auth/login', { password: document.getElementById('p').value }); };")


def setup_page(code):
    if not auth.setup_valid(code):
        return card_page(
            "<h1>Link expired</h1><p>This link was already used or is older than "
            "20 minutes. Hold the first button on the frame for eight seconds to "
            "get a new one.</p>", "")
    return card_page(
        '<h1>Choose a password</h1><p>It opens this frame\'s settings. '
        f'At least {auth.MIN_PASSWORD} characters.</p>'
        '<input id="p" type="password" placeholder="new password" '
        'autocomplete="new-password" autofocus>'
        '<input id="q" type="password" placeholder="again" autocomplete="new-password">'
        '<button>Save</button>',
        "document.getElementById('f').onsubmit = (e) => { e.preventDefault();"
        " const p = document.getElementById('p').value;"
        " if (p !== document.getElementById('q').value) {"
        " document.getElementById('err').textContent = 'The two passwords differ'; return; }"
        " post('/api/auth/setup', { code: new URLSearchParams(location.search).get('code'),"
        " password: p }); };")


# ---------------- who may call what ----------------

PUBLIC = {"/", "/login", "/setup", "/apple-touch-icon.png", "/spotify/callback",
          "/api/auth/login", "/api/auth/setup", "/api/auth/logout"}
DEVICE_PREFIXES = ("/api/frame/", "/api/wait/", "/api/version/", "/api/firmware")
OWNER_PREFIXES = ("/api/auth/", "/api/calendar/", "/api/spotify/disconnect",
                  "/spotify/login")


def allowed_roles(method, path):
    """Roles that may call this route; None means anyone."""
    if path in PUBLIC or path.startswith("/join/"):
        return None
    if path.startswith(DEVICE_PREFIXES):
        return {"device"}
    if path.startswith("/api/v1/"):
        return {"api", "owner"}
    if path.startswith(OWNER_PREFIXES):
        return {"owner"}
    if path == "/api/settings" and method != "GET":
        return {"owner"}
    if path.startswith("/api/photos/") and method == "DELETE":
        return {"owner"}
    return {"owner", "guest"}


def caller_role(request):
    if auth.is_device(request.headers.get("x-token", "")):
        return "device"
    bearer = request.headers.get("authorization", "")
    if bearer.lower().startswith("bearer ") and auth.key_ok(bearer[7:].strip()):
        return "api"
    return auth.read_session(request.cookies.get(auth.COOKIE))


@app.middleware("http")
async def gate(request: Request, call_next):
    role = caller_role(request)
    request.state.role = role
    path = request.url.path
    if BASE and path.startswith(BASE):     # proxy or mount that keeps the prefix
        path = path[len(BASE):] or "/"
    need = allowed_roles(request.method, path)
    if need is not None and role not in need:
        if request.method == "GET" and not path.startswith("/api/"):
            return RedirectResponse(BASE + "/", status_code=303)
        return JSONResponse({"detail": "not allowed" if role else "log in first"},
                            status_code=403 if role else 401)
    # cookie-authenticated writes must come from our own pages
    if role in ("owner", "guest") and request.method not in ("GET", "HEAD"):
        origin = request.headers.get("origin")
        if origin and origin.split("://", 1)[-1] != request.headers.get("host", ""):
            return JSONResponse({"detail": "cross-site request refused"}, status_code=403)
    return await call_next(request)


def check(*_):
    """Kept so older route bodies read the same; the gate above decides."""


def start_session(response, role):
    response.set_cookie(auth.COOKIE, auth.make_session(role),
                        max_age=auth.SESSION_DAYS * 86400, httponly=True,
                        secure=config.SECURE_COOKIES, samesite="lax",
                        path=BASE or "/")
    return response


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    role = request.state.role
    if role not in ("owner", "guest"):
        return HTMLResponse(login_page(), headers={"Cache-Control": "no-store"})
    with open(os.path.join(STATIC_DIR, "index.html"), encoding="utf-8") as f:
        html = f.read()
    html = html.replace("__GF_BASE__", BASE).replace("__GF_ROLE__", role)
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})


@app.get("/setup", response_class=HTMLResponse)
def setup(code: str = Query("")):
    return HTMLResponse(setup_page(code), headers={"Cache-Control": "no-store",
                                                   "Referrer-Policy": "no-referrer"})


@app.get("/join/{code}")
def join(code: str, request: Request):
    """Family invite link: signs this browser in as a guest."""
    resp = RedirectResponse(BASE + "/", status_code=303)
    if request.state.role == "owner":
        return resp                      # the owner testing their own link
    if not auth.guest_ok(code):
        return HTMLResponse(card_page(
            "<h1>Link no longer valid</h1><p>The owner made a new invite link. "
            "Ask them for it, or scan the code on the frame.</p>", ""), status_code=404)
    return start_session(resp, "guest")


@app.post("/api/auth/login")
async def auth_login(request: Request):
    wait = auth.login_wait()
    if wait:
        raise HTTPException(429, f"Too many tries. Wait {wait} s.")
    body = await request.json()
    ok = auth.check_password(str(body.get("password") or ""))
    auth.note_login(ok)
    if not ok:
        raise HTTPException(401, "Wrong password")
    return start_session(JSONResponse({"ok": True}), "owner")


@app.post("/api/auth/setup")
async def auth_setup(request: Request):
    body = await request.json()
    if not auth.setup_valid(str(body.get("code") or "")):
        raise HTTPException(400, "This link has expired. Get a new one from the frame.")
    try:
        auth.set_password(str(body.get("password") or ""))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return start_session(JSONResponse({"ok": True}), "owner")


@app.post("/api/auth/logout")
def auth_logout():
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(auth.COOKIE, path=BASE or "/")
    return resp


@app.get("/api/auth/info")
def auth_info():
    return {"invite_url": f"{config.PUBLIC_BASE_URL}/join/{auth.guest_code()}",
            "keys": auth.list_keys(),
            "api_url": f"{config.PUBLIC_BASE_URL}/api/v1/photo"}


@app.post("/api/auth/password")
async def auth_password(request: Request):
    body = await request.json()
    wait = auth.login_wait()
    if wait:
        raise HTTPException(429, f"Too many tries. Wait {wait} s.")
    ok = auth.check_password(str(body.get("current") or ""))
    auth.note_login(ok)
    if not ok:
        raise HTTPException(403, "The current password is wrong")
    try:
        auth.set_password(str(body.get("new") or ""))
    except ValueError as e:
        raise HTTPException(400, str(e))
    # every other owner session ended with the change; keep this one
    return start_session(JSONResponse({"ok": True}), "owner")


@app.post("/api/auth/invite/renew")
def auth_invite_renew():
    return {"invite_url": f"{config.PUBLIC_BASE_URL}/join/{auth.renew_guest()}"}


@app.post("/api/auth/keys")
async def auth_key_create(request: Request):
    body = await request.json()
    try:
        key_id, key = auth.create_key(str(body.get("name") or ""))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"id": key_id, "key": key}      # shown once, only its hash is kept


@app.delete("/api/auth/keys/{key_id}")
def auth_key_delete(key_id: str):
    auth.delete_key(key_id)
    return {"ok": True}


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
    q = render.dither_for(modes.BUILDERS[mode]())
    data = render.pack_quantized(q)
    c = {"v": v, "data": data, "etag": render.frame_etag(data),
         "png": render.preview_jpeg(q)}
    _frame_cache[mode] = c
    return c


# ---------------- device API ----------------

def link_page(mode):
    """QR page for the frame: invite for family, or a one-time link to choose
    the owner password (first setup, or 'reset' = 8 s hold on the OK button)."""
    if mode == "reset" or not auth.has_owner():
        first = not auth.has_owner()
        url = f"{config.PUBLIC_BASE_URL}/setup?code={auth.mint_setup()}"
        return modes.access_frame(
            url, "Set up this frame" if first else "New password",
            "scan to choose the owner password", "valid for 20 minutes, one use")
    return modes.access_frame(
        f"{config.PUBLIC_BASE_URL}/join/{auth.guest_code()}", "Send to this frame",
        "drawings and photos, from your phone", "scan to open")

def device_report(request):
    """What the frame says about itself in its request headers (firmware
    build 4 and later): Wi-Fi signal, network name, firmware build."""
    out, h = {}, request.headers
    try:
        if h.get("x-rssi"):
            out["rssi"] = max(-120, min(0, int(h["x-rssi"])))
    except ValueError:
        pass
    if h.get("x-ssid"):
        out["ssid"] = h["x-ssid"][:32]
    if h.get("x-fw", "").isdigit():
        out["fw"] = int(h["x-fw"])
    return out


def frame_status(role):
    """Is the frame reachable, how good is its Wi-Fi, and has the picture
    people last asked for reached the glass?"""
    import time as _t
    st, now = modes.get_state(), _t.time()
    try:
        age = (datetime.datetime.now()
               - datetime.datetime.fromisoformat(st["last_seen"])).total_seconds()
    except (KeyError, TypeError, ValueError):
        age = None
    dl_at, poll_at = st.get("dl_at") or 0, st.get("poll_at") or 0
    dl_age = now - dl_at
    # a redraw keeps the frame silent for a while, so a recent download
    # also counts as a sign of life
    online = (age is not None and age < 90) or dl_age < 240
    ov = st.get("pending_override")
    target = ov if ov in modes.BUILDERS else st.get("mode")
    delivery = None
    if target in modes.BUILDERS:
        if (ov is None and st.get("shown_mode") == target
                and st.get("shown_ver") == modes.content_version(target)):
            delivery = "shown"
        elif st.get("dl_mode") == target and dl_at > poll_at:
            # downloaded, and no word from the frame since
            delivery = "drawing" if dl_age < 240 else "stuck"
        elif not online:
            delivery = "offline"
        elif poll_at:
            delivery = "waiting"
    out = {"online": online, "age_s": None if age is None else int(age),
           "mode": st.get("mode"), "target": target, "delivery": delivery,
           "rssi": st.get("rssi") if online else None, "fw": st.get("fw")}
    if role == "owner":
        out["ssid"] = st.get("ssid")
    return out


@app.get("/api/frame/{mode}")
def frame(mode: str, request: Request,
          nav: str = Query(None),
          x_token: str = Header(""),
          x_device: str = Header("")):
    if mode in ("access", "reset"):
        # long press on the frame. Never cached: a setup code is single-use.
        modes.set_state(last_seen=datetime.datetime.now().isoformat(timespec="seconds"))
        data = render.pack_quantized(render.dither(link_page(mode)))
        return Response(content=data, media_type="application/octet-stream",
                        headers={"ETag": render.frame_etag(data), "X-Active-Mode": mode,
                                 "X-Frame-Size": str(len(data))})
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
    if x_device:
        import time as _t
        updates.update(dl_mode=effective, dl_at=_t.time(), **device_report(request))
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
    if mode not in modes.BUILDERS or mode in ("birthday", "access"):
        raise HTTPException(404)
    return Response(content=build_mode(mode)["png"], media_type="image/jpeg")


@app.get("/api/status")
def status(request: Request, token: str = Query("")):
    check(token)
    return {**modes.get_state(), "photos": modes.list_photos(),
            "photo_turns": modes.photo_turns(),
            "frame": frame_status(request.state.role)}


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


def show_photo(name, **extra):
    """Put this photo on the frame now: make it the current one, switch the
    frame to its photo screen, and turn museum art off, which would
    otherwise be shown in place of the photos."""
    st = modes.get_settings()
    if st.get("art_mode"):
        st["art_mode"] = False
        modes.save_settings(st)
    modes.set_state(photo_index=modes.list_photos().index(name),
                    pending_override="photo", **extra)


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
    show_photo(name)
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
    show_photo(name, last_rotate=_t.time())
    bump()
    return {"ok": True}


@app.post("/api/photos/rotate")
async def rotate_photo(request: Request, token: str = Query("")):
    check(token)
    name = (await request.json()).get("name")
    if name not in modes.list_photos():
        raise HTTPException(404, "photo not found")
    turns = modes.rotate_photo(name)
    bump()
    return {"ok": True, "turns": turns}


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


# ---------------- script API (API key or owner) ----------------

@app.post("/api/v1/photo")
async def v1_photo(request: Request, show: int = Query(1), name: str = Query("")):
    """Add a picture. Body: the image bytes, or a multipart form with a 'file'
    field. show=1 (default) also puts it on the frame now."""
    ctype = request.headers.get("content-type", "")
    if ctype.startswith("multipart/form-data"):
        form = await request.form()
        up = form.get("file")
        if up is None or not hasattr(up, "read"):
            raise HTTPException(400, "send the image in a form field called 'file'")
        blob, fname = await up.read(), (up.filename or "photo.jpg")
    else:
        blob, fname = await request.body(), (name or "photo.jpg")
    if not blob:
        raise HTTPException(400, "empty body")
    if len(blob) > 25 * 1024 * 1024:
        raise HTTPException(413, "file too large")
    try:
        saved = modes.add_photo(fname, blob)
    except Exception:
        raise HTTPException(400, "not a valid image")
    if show:
        show_photo(saved)
    bump()
    return {"ok": True, "name": saved, "shown": bool(show)}


@app.post("/api/v1/message")
async def v1_message(request: Request):
    """Show a text message on the frame. JSON body: {"text": "..."}."""
    body = await request.json()
    text = str(body.get("text") or "").strip()
    if not text:
        raise HTTPException(400, "empty message")
    modes.set_message(text[:500], None, None)
    modes.set_state(pending_override="message")
    bump()
    return {"ok": True}


@app.get("/api/v1/status")
def v1_status():
    st = modes.get_state()
    return {"last_seen": st.get("last_seen"), "mode": st.get("mode"),
            "fw_version": st.get("fw_version"), "photos": len(modes.list_photos())}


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
    seen = {"last_seen": datetime.datetime.now().isoformat(timespec="seconds"),
            "mode": mode}
    if request.headers.get("x-device"):
        # the frame only sends the version of a picture once it is on the glass
        seen.update(shown_mode=mode, shown_ver=ver, poll_at=_t.time(),
                    **device_report(request))
    modes.set_state(**seen)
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
    if mode not in modes.BUILDERS or mode in ("birthday", "access"):
        raise HTTPException(400, f"unknown mode {mode}")
    if request.state.role == "guest" and mode not in ("message", "photo"):
        raise HTTPException(403, "Only the owner can switch to that")
    modes.set_state(pending_override=mode)
    bump()
    return {"ok": True, "mode": mode}


# ---------------- settings ----------------

@app.get("/api/settings")
def get_settings(request: Request, token: str = Query("")):
    # birthday_today is computed, never stored — the POST whitelist below
    # can't accidentally persist it
    accents = [{"key": k, "name": v[0], "accent": v[1], "accent2": v[2]}
               for k, v in modes.ACCENTS.items()]
    full = {**modes.get_settings(), "birthday_today": modes.birthday_today(),
            "accents": accents}
    if request.state.role == "guest":     # no calendar link, town or birthday
        keep = ("owner", "tagline", "accent", "accents", "photo_rotate",
                "photo_interval_min", "art_mode")
        return {k: full[k] for k in keep if k in full}
    return full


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
           "account": None, "login_url": BASE + "/spotify/login"}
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

_sp_states = {}     # OAuth state -> expiry; issued to a logged-in owner

@app.get("/spotify/login")
def spotify_login(token: str = Query("")):
    check(token)
    import spotify as sp
    if not sp.configured():
        raise HTTPException(500, "Set SPOTIFY_CLIENT_ID / SPOTIFY_CLIENT_SECRET first")
    import secrets
    import time
    now = time.time()
    for k in [k for k, t in _sp_states.items() if t < now]:
        del _sp_states[k]
    state = secrets.token_urlsafe(16)
    _sp_states[state] = now + 600
    return RedirectResponse(sp.login_url(state=state))


@app.get("/spotify/callback")
def spotify_callback(code: str = Query(None), state: str = Query(""),
                     error: str = Query(None)):
    import time
    if _sp_states.pop(state, 0) < time.time():   # must come from our own login
        raise HTTPException(400, "Spotify login expired, start it again from the app")
    if error or not code:
        return HTMLResponse(f"<h2>Spotify login failed: {error}</h2>")
    import spotify as sp
    sp.exchange_code(code)
    bump()
    return HTMLResponse("<h2>Spotify connected! You can close this tab.</h2>"
                        "<p>The frame will show the music on its next check.</p>")
