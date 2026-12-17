"""Who may do what.

Four kinds of caller:
  device  the frame itself, X-Token header = GIFT_TOKEN (its device code)
  owner   logged in with the owner password (session cookie)
  guest   opened the invite link (session cookie); can post, cannot configure
  api     a script with an API key (Authorization: Bearer gfk_...)

Everything is kept in <DATA_DIR>/auth.json. Passwords and API keys are stored
as hashes only. Changing the password or renewing the invite link raises a
version number, which ends every session issued before it.
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time

import config

FILE = os.path.join(config.DATA_DIR, "auth.json")
COOKIE = "gf_session"
SESSION_DAYS = 365
MIN_PASSWORD = 8
_lock = threading.RLock()


def _load():
    try:
        with open(FILE, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    changed = False
    if "secret" not in d:
        d["secret"] = secrets.token_urlsafe(32); changed = True
    if "guest" not in d:
        d["guest"] = {"code": secrets.token_urlsafe(12), "ver": 1}; changed = True
    d.setdefault("keys", [])
    if changed:
        _save(d)
    return d


def _save(d):
    tmp = FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1)
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, FILE)


def _eq(a, b):
    return hmac.compare_digest(a.encode(), b.encode())


def _sha(s):
    return hashlib.sha256(s.encode()).hexdigest()


# ---------------- device ----------------

def is_device(token):
    return bool(token) and _eq(token, config.TOKEN)


# ---------------- owner password ----------------

def _scrypt(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)


def has_owner():
    with _lock:
        return "owner" in _load()


def set_password(password):
    if len(password) < MIN_PASSWORD:
        raise ValueError(f"Use at least {MIN_PASSWORD} characters")
    if len(password) > 200:
        raise ValueError("That password is too long")
    salt = secrets.token_bytes(16)
    with _lock:
        d = _load()
        ver = d.get("owner", {}).get("ver", 0) + 1
        d["owner"] = {"salt": base64.b64encode(salt).decode(),
                      "hash": base64.b64encode(_scrypt(password, salt)).decode(),
                      "ver": ver}
        d.pop("setup", None)          # any outstanding setup link is spent
        _save(d)


def check_password(password):
    with _lock:
        o = _load().get("owner")
    if not o or not password or len(password) > 200:
        return False
    got = _scrypt(password, base64.b64decode(o["salt"]))
    return hmac.compare_digest(got, base64.b64decode(o["hash"]))


# wrong-password throttle: after 5 misses, each further try waits longer
_fails = {"n": 0, "until": 0.0}


def login_wait():
    """Seconds the caller must wait before another password try (0 = go)."""
    return max(0, int(_fails["until"] - time.time() + 0.999))


def note_login(ok):
    if ok:
        _fails["n"] = 0; _fails["until"] = 0.0
        return
    _fails["n"] += 1
    if _fails["n"] >= 5:
        _fails["until"] = time.time() + min(900, 5 * 2 ** (_fails["n"] - 5))


# ---------------- one-time setup / reset code ----------------

def mint_setup(minutes=20):
    """New one-time code for choosing the owner password. Replaces any older one."""
    code = secrets.token_urlsafe(9)
    with _lock:
        d = _load()
        d["setup"] = {"hash": _sha(code), "exp": time.time() + minutes * 60}
        _save(d)
    return code


def setup_valid(code):
    with _lock:
        s = _load().get("setup")
    return bool(s and code and time.time() < s["exp"] and _eq(_sha(code), s["hash"]))


# ---------------- sessions ----------------

def _ver(d, role):
    return d["owner"]["ver"] if role == "owner" else d["guest"]["ver"]


def _sign(d, body):
    return hmac.new(d["secret"].encode(), body.encode(), hashlib.sha256).hexdigest()[:40]


def make_session(role):
    with _lock:
        d = _load()
        body = f"{role}.{_ver(d, role)}.{int(time.time()) + SESSION_DAYS * 86400}"
        return f"{body}.{_sign(d, body)}"


def read_session(cookie):
    """'owner', 'guest' or None."""
    try:
        role, ver, exp, sig = (cookie or "").split(".")
        if role not in ("owner", "guest"):
            return None
        with _lock:
            d = _load()
            if role == "owner" and "owner" not in d:
                return None
            body = f"{role}.{ver}.{exp}"
            if not _eq(sig, _sign(d, body)):
                return None
            if int(exp) < time.time() or int(ver) != _ver(d, role):
                return None
        return role
    except (ValueError, KeyError):
        return None


# ---------------- family invite ----------------

def guest_code():
    with _lock:
        return _load()["guest"]["code"]


def guest_ok(code):
    return bool(code) and _eq(code, guest_code())


def renew_guest():
    """New invite link; everyone who joined with the old one is signed out."""
    with _lock:
        d = _load()
        d["guest"] = {"code": secrets.token_urlsafe(12), "ver": d["guest"]["ver"] + 1}
        _save(d)
        return d["guest"]["code"]


# ---------------- API keys ----------------

def list_keys():
    with _lock:
        return [{k: v for k, v in key.items() if k != "hash"} for key in _load()["keys"]]


def create_key(name):
    name = (name or "").strip()[:40] or "script"
    key = "gfk_" + secrets.token_urlsafe(30)
    with _lock:
        d = _load()
        if len(d["keys"]) >= 20:
            raise ValueError("Delete a key first (20 at most)")
        entry = {"id": secrets.token_hex(4), "name": name, "hash": _sha(key),
                 "created": time.strftime("%Y-%m-%d"), "last_used": ""}
        d["keys"].append(entry)
        _save(d)
    return entry["id"], key


def delete_key(key_id):
    with _lock:
        d = _load()
        d["keys"] = [k for k in d["keys"] if k["id"] != key_id]
        _save(d)


def key_ok(key):
    if not key or not key.startswith("gfk_"):
        return False
    h = _sha(key)
    with _lock:
        d = _load()
        for k in d["keys"]:
            if hmac.compare_digest(k["hash"], h):
                today = time.strftime("%Y-%m-%d")
                if k.get("last_used") != today:
                    k["last_used"] = today
                    _save(d)
                return True
    return False
