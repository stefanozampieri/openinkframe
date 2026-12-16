"""Per-instance configuration, read once from environment variables.

GIFT_TOKEN       required  shared secret for the web app and the frame
PUBLIC_BASE_URL  optional  address people reach this server at (used in QR
                           codes and the Spotify redirect); default is local
DATA_DIR         optional  where photos, settings and logins are stored;
                           default is ./data next to the code
FIRMWARE_DIR     optional  where signed firmware builds for over-the-air
                           update are placed; default is <DATA_DIR>/firmware
"""
import os
import sys

APP_DIR = os.path.dirname(os.path.abspath(__file__))

TOKEN = os.environ.get("GIFT_TOKEN", "").strip()
if not TOKEN or TOKEN == "changeme":
    sys.exit("GIFT_TOKEN is not set. Choose a long random value, e.g.\n"
             "  python -c \"import secrets; print(secrets.token_urlsafe(24))\"")

PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "http://127.0.0.1:8080").rstrip("/")
DATA_DIR = os.path.abspath(os.environ.get("DATA_DIR") or os.path.join(APP_DIR, "data"))
os.makedirs(DATA_DIR, exist_ok=True)
FIRMWARE_DIR = os.path.abspath(os.environ.get("FIRMWARE_DIR")
                               or os.path.join(DATA_DIR, "firmware"))
