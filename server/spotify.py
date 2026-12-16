"""Spotify Web API: OAuth (authorization code) + currently-playing.

Needs env vars SPOTIFY_CLIENT_ID / SPOTIFY_CLIENT_SECRET and a redirect URI of
<PUBLIC_BASE_URL>/spotify/callback registered in the Spotify app settings.
Tokens are stored in data/spotify.json after the one-time login.
"""
import base64
import json
import os
import time
import urllib.parse

import requests

import config

CLIENT_ID = os.environ.get("SPOTIFY_CLIENT_ID", "")
CLIENT_SECRET = os.environ.get("SPOTIFY_CLIENT_SECRET", "")
BASE_URL = config.PUBLIC_BASE_URL
REDIRECT_URI = BASE_URL + "/spotify/callback"
SCOPES = "user-read-currently-playing user-read-playback-state"

TOKEN_FILE = os.path.join(config.DATA_DIR, "spotify.json")


def configured():
    return bool(CLIENT_ID and CLIENT_SECRET)


def connected():
    return os.path.exists(TOKEN_FILE)


def login_url(state):
    return "https://accounts.spotify.com/authorize?" + urllib.parse.urlencode({
        "client_id": CLIENT_ID, "response_type": "code",
        "redirect_uri": REDIRECT_URI, "scope": SCOPES, "state": state,
    })


def _basic_auth():
    return {"Authorization": "Basic " + base64.b64encode(
        f"{CLIENT_ID}:{CLIENT_SECRET}".encode()).decode()}


def exchange_code(code):
    r = requests.post("https://accounts.spotify.com/api/token", data={
        "grant_type": "authorization_code", "code": code,
        "redirect_uri": REDIRECT_URI,
    }, headers=_basic_auth(), timeout=10)
    r.raise_for_status()
    tok = r.json()
    tok["expires_at"] = time.time() + tok.get("expires_in", 3600) - 60
    with open(TOKEN_FILE, "w") as f:
        json.dump(tok, f)


def _access_token():
    with open(TOKEN_FILE) as f:
        tok = json.load(f)
    if time.time() >= tok.get("expires_at", 0):
        r = requests.post("https://accounts.spotify.com/api/token", data={
            "grant_type": "refresh_token",
            "refresh_token": tok["refresh_token"],
        }, headers=_basic_auth(), timeout=10)
        r.raise_for_status()
        fresh = r.json()
        tok["access_token"] = fresh["access_token"]
        if "refresh_token" in fresh:
            tok["refresh_token"] = fresh["refresh_token"]
        tok["expires_at"] = time.time() + fresh.get("expires_in", 3600) - 60
        with open(TOKEN_FILE, "w") as f:
            json.dump(tok, f)
    return tok["access_token"]


def currently_playing():
    """Returns dict(track, artists, album, art_url, playing) or None if idle."""
    r = requests.get("https://api.spotify.com/v1/me/player/currently-playing",
                     headers={"Authorization": "Bearer " + _access_token()},
                     timeout=10)
    if r.status_code == 204 or not r.content:
        return None
    r.raise_for_status()
    j = r.json()
    item = j.get("item")
    if not item:
        return None
    images = item.get("album", {}).get("images", [])
    return {
        "track": item.get("name", "?"),
        "artists": ", ".join(a["name"] for a in item.get("artists", [])),
        "album": item.get("album", {}).get("name", ""),
        "art_url": images[0]["url"] if images else None,
        "playing": bool(j.get("is_playing")),
        "url": item.get("external_urls", {}).get("spotify"),
    }


def profile():
    """Display name of the connected account (basic profile, no extra scope)."""
    r = requests.get("https://api.spotify.com/v1/me",
                     headers={"Authorization": "Bearer " + _access_token()},
                     timeout=10)
    r.raise_for_status()
    j = r.json()
    return {"name": j.get("display_name") or j.get("id", "?"), "id": j.get("id")}


def disconnect():
    if os.path.exists(TOKEN_FILE):
        os.remove(TOKEN_FILE)


def fetch_art(url):
    r = requests.get(url, timeout=10)
    r.raise_for_status()
    return r.content
