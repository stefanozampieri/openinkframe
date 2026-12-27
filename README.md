# OpenInkFrame

A 13.3" colour e-ink picture frame you can give to someone. It shows a
dashboard (weather, calendar), photos, museum art, the song playing on
Spotify, or a message sent from a phone. Everything is drawn by a small
server; the frame only downloads finished pictures and displays them.

**What you need to buy:**

- the screen and its controller: Seeed's
  [XIAO ePaper DIY Kit EE02 for 13.3" Spectra 6](https://www.seeedstudio.com/XIAO-ePaper-DIY-Kit-EE02-for-13-3-Spectratm-6-E-Ink.html);
- a picture frame: this build uses a
  [Debex 30 × 40 cm clip-on frame](https://www.galaxus.ch/fr/s14/product/debex-cadre-photo-a-clipser-30-x-40-cm-cadre-photo-8364441);
- a USB-C power supply, and a 3D printer (or a print service) for the case
  and corner keys in `hardware/`.

![How the pieces fit together](docs/img/setup.png)

In one glance:

1. You flash the firmware onto the frame once, over USB.
2. You run the server somewhere with a public HTTPS address (a small VPS is
   enough). It draws every screen and serves the web app.
3. The frame, on home Wi-Fi, keeps asking the server "anything new?" and
   shows whatever picture comes back. Nothing in the home has to be opened to
   the internet.
4. The owner logs in with a password. Family members open an invite link, or
   scan the QR code the frame shows, and can then send drawings and photos.
   Scripts can push pictures with an API key.
5. Later firmware updates reach the frame over Wi-Fi (optional, signed).

## The web app

| Dashboard | Draw a message |
|---|---|
| ![Dashboard tab](docs/img/app-today.png) | ![Draw tab](docs/img/app-draw.png) |

| Settings, with six colour themes | On a phone |
|---|---|
| ![Settings](docs/img/app-settings.png) | <img src="docs/img/app-phone.png" width="300" alt="Phone view"> |

The name, tagline and colour theme are set in the app, so each frame gets
its own look without editing code.

## Hardware

- Panel: Seeed 13.3" E Ink Spectra 6, 1200x1600 portrait, 6 colours
  (black/white/red/green/blue/yellow). No partial refresh: every update is a
  full ~30 s flashing cycle.
- Controller: XIAO ePaper Display Board EE02 (XIAO ESP32-S3 Plus), powered
  over USB-C and left on.
- Panel and controller were bought together as Seeed's
  [XIAO ePaper DIY Kit EE02 for 13.3" Spectra 6](https://www.seeedstudio.com/XIAO-ePaper-DIY-Kit-EE02-for-13-3-Spectratm-6-E-Ink.html).
- Picture frame: a [Debex 30 × 40 cm clip-on frame](https://www.galaxus.ch/fr/s14/product/debex-cadre-photo-a-clipser-30-x-40-cm-cadre-photo-8364441).
  The CAD in `hardware/` is fitted to this one.

## The frame and the case

![Exploded view](docs/img/exploded.png)

The panel sits in an ordinary 30 × 40 cm picture frame (a
[Debex clip-on frame](https://www.galaxus.ch/fr/s14/product/debex-cadre-photo-a-clipser-30-x-40-cm-cadre-photo-8364441))
behind a mat. Four
3D-printed corner keys hold it in place. Its flex cable passes through a slot
in the backboard to a 3D-printed case on the back, which holds the EE02
driver board and brings its three buttons and power switch to the edge.

The parametric CAD sources are in `hardware/cadai/`, with the printable
parts as STEP files in `hardware/cadai/imported/`. See `hardware/README.md` for the part list. The case
design is still being revised, so check the fit before printing a batch.

## How it works

- `server/` is a Python (FastAPI) app. It renders each mode to a 1200x1600
  image, dithers it to the panel's 6 inks and serves it as packed 4-bit data.
  It also serves the web app used to send messages, upload photos and change
  settings.
- `eink_frame/` is the firmware. It holds a long-poll against the server
  (`/api/wait/<mode>`), so new content starts drawing about 1 s after it
  exists. The last frame of each mode is cached in PSRAM and on FATFS, so
  switching modes is quick and survives a power cut.
- One server copy serves one frame. Run one copy per frame (see `deploy/`).

## Server setup

```bash
cd server
python -m venv venv && . venv/bin/activate
pip install -r requirements.txt
pip install playwright && playwright install chromium   # optional, nicer dashboard
export GIFT_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(24))')"
export PUBLIC_BASE_URL="https://frame.example.org"
uvicorn app:app --host 127.0.0.1 --port 8080
```

Configuration is by environment variable:

| Variable | Required | Meaning |
|---|---|---|
| `GIFT_TOKEN` | yes | The frame's device code, also flashed into the frame. People never type it. The server refuses to start without it. |
| `PUBLIC_BASE_URL` | for real use | Address people reach the server at. Used in QR codes, links and the Spotify redirect. May include a path (`https://frames.example.org/mom`) when the reverse proxy strips it. |
| `DATA_DIR` | no | Where photos, settings and logins are stored. Default: `server/data`. |
| `FIRMWARE_DIR` | no | Where signed firmware builds for over-the-air update are placed. Default: `<DATA_DIR>/firmware`. |
| `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET` | no | Enables the Spotify mode. Register `<PUBLIC_BASE_URL>/spotify/callback` as redirect URI. |

Put it behind HTTPS with a reverse proxy. `deploy/` has a systemd unit, an
env file template and a Caddy example, including how to run several frames
behind one address.

## Who can do what

| Who | How they get in | What they can do |
|---|---|---|
| Owner | Password, chosen at first setup, changed in Settings | Everything |
| Family | Invite link from Settings, or the QR code on the frame | Send drawings and photos, show, turn or remove a photo |
| Scripts | API key created in Settings | Push a picture or a text message |
| The frame | Its device code (`GIFT_TOKEN`) | Fetch pictures and firmware |

- **First setup:** hold any button on the frame for two seconds. While the
  frame has no owner it shows a one-time QR code; scan it and choose the
  password. Without the frame at hand, run `python manage.py setup-link`
  on the server.
- **Family:** copy the invite link from Settings, or let people scan the QR
  code the frame shows on a two-second hold. "New link" in Settings signs
  out everyone who used the old one.
- **Forgotten password:** hold the first button (OK) for eight seconds and
  scan the code. Whoever can reach the frame's buttons can therefore take
  it over; that is intended for a picture frame in a home.
- **Scripts:**

  ```bash
  curl -X POST "$URL/api/v1/photo" -H "Authorization: Bearer $KEY" \
       -H "Content-Type: image/jpeg" --data-binary @picture.jpg
  curl -X POST "$URL/api/v1/message" -H "Authorization: Bearer $KEY" \
       -H "Content-Type: application/json" -d '{"text": "Dinner at 7"}'
  ```

  `photo` adds the picture and shows it at once; add `?show=0` to only add
  it. `GET /api/v1/status` tells when the frame was last seen.

The password and the API keys are stored as hashes in `<DATA_DIR>/auth.json`.

## Firmware setup

1. Copy `eink_frame/config.h.example` to `eink_frame/config.h`. You can
   fill in the Wi-Fi, `SERVER_URL` and `AUTH_TOKEN` (the device code, the
   same value as `GIFT_TOKEN`), or leave them out and enter them on the frame's setup page.
2. Build and flash (see "Build & flash" below).

Wi-Fi, server address and device code are stored on the frame itself.
`config.h` only provides the values for the very first start, so the same
firmware build works on every frame and an update never changes them.

Using the frame:

- Buttons: GPIO 3 / 5 = previous / next mode, GPIO 2 = OK (next photo, or
  force a refresh). The LED is on while the frame is busy.
- Long-press any button (~1.2 s): the frame shows a QR code that opens the
  web app, so anyone standing at the frame can connect.
- Setup page: the frame opens a hotspot (`GiftFrame-Setup` / `giftframe`
  unless changed in `config.h`) and shows two QR codes. Join it and a page
  opens (http://192.168.4.1) where you set the Wi-Fi network, the server
  address and the device code. It appears:
  - when the stored Wi-Fi fails at boot (~25 s). The frame keeps retrying
    the old network every 3 min, and reboots into setup after 15 min offline;
  - when Wi-Fi, server address or device code have never been set;
  - when you hold the OK button for 2 s while powering the frame on. Any
    button, or 15 minutes, leaves it again without changes.

## Over-the-air firmware updates

Optional. Once a frame has been flashed over USB with a firmware that
contains your public key, later builds can be installed over Wi-Fi.

One-time setup:

```bash
pip install cryptography
python tools/ota.py keygen
```

This writes the private key to `ota_key.local.pem` (git-ignored; back it up
and keep it private) and prints an `OTA_PUBLIC_KEY` line. Paste that line
into `eink_frame/config.h` and flash the frame over USB.

Publishing a new build:

1. Raise `FW_VERSION` in `eink_frame/version.h` by one.
2. Compile with `--output-dir build`, then sign:
   `python tools/ota.py sign build/eink_frame.ino.bin`
3. Copy `firmware_out/frame-<N>.bin` and `frame-<N>.sig` into the server's
   `FIRMWARE_DIR`.

How it behaves:

- The frame checks at boot and every 6 hours, downloads a higher build into
  its spare slot, verifies the signature, restarts and redraws.
- A new build must reach the server within 10 minutes of starting. If it
  does not (crash, cannot join Wi-Fi), the frame returns to the previous
  build and ignores that build number from then on; publish the fix under
  the next number.
- There is no upload page on purpose: firmware must not be replaceable from
  the web app, whose login is shared with
  everyone near the frame, so builds are placed on the server as files.
- `GET /api/status` reports the build each frame last announced
  (`fw_version`).
- A frame whose `config.h` has no `OTA_PUBLIC_KEY` never updates itself.

## Security notes

- Logins are session cookies; nothing secret is in the web app's address.
  The invite link and the one-time setup link are secrets while valid.
- Physical access to the frame gives ownership (eight-second hold, see
  above).
- The frame checks the server's HTTPS certificate against the public
  certificate authorities built into the ESP32 core (Mozilla's list), and
  gets the date from internet time servers to do so. `#define TLS_INSECURE`
  in `config.h` turns the check off for a private certificate; then anyone
  on the network path could read the device code and request a
  password-reset code. A plain `http://` server address has the same
  weakness.
- If the frame cannot reach its server, its setup page shows the last
  reason (no answer, certificate check failed, device code refused).
- Wrong passwords are slowed down after five tries. There is one owner
  account per frame and no per-person accounts.
- Over-the-air firmware is accepted only if it is signed with your key
  (see below), so neither a leaked login nor a leaked device code lets anyone replace
  the firmware.

## Licence

MIT, see `LICENSE`. `eink_frame/frame_qrcode.[ch]` is the
[ricmoo/QRCode](https://github.com/ricmoo/QRCode) library (MIT, renamed
because the ESP32 core ships a conflicting `qrcode.h`).

## Dashboard rendering

The dashboard is designed in HTML/CSS (`server/html_dash.py`) and rendered to a
1200x1600 screenshot by headless Chromium (Playwright, spawned as a subprocess
via `render_html.py`), then dithered like any image. `server/widgets.py` (PIL)
is the automatic fallback if Chromium fails. E-ink design rules learned:
warm gradients (red/orange/yellow) dither beautifully; flat tints halftone
evenly; purple/pink/navy gradients turn to noise (no purple ink); text and
hairlines stay pure black/white — `_snap_neutrals()` forces near-gray pixels
to b/w before dithering so type stays print-sharp; gauge rings use exact ink
colors (zero dither). Widget layout is user-composed in the app (Dashboard tab).

## Sketches

- `eink_dashboard/` — mock dashboard drawn with Seeed_GFX primitives
- `eink_photo/` — full-screen dithered image (`image.h` generated by `img2epaper.py`)
- `img2epaper.py` — dithers any jpg/png (or `--generate` sunset test scene) to the
  panel's 6 colors and emits a packed 4-bit C header + preview PNG

## Build & flash

Library: [Seeed_GFX](https://github.com/Seeed-Studio/Seeed_GFX) cloned into your Arduino `libraries` folder. Each sketch needs a `driver.h` with:

```cpp
#define BOARD_SCREEN_COMBO 510   // 13.3" six-color ePaper (T133A01)
#define USE_XIAO_EPAPER_DISPLAY_BOARD_EE02
```

```bash
arduino-cli compile -b "esp32:esp32:XIAO_ESP32S3_Plus:PSRAM=opi,FlashSize=16M,PartitionScheme=app3M_fat9M_16MB" <sketch_dir>
arduino-cli upload  -b "esp32:esp32:XIAO_ESP32S3_Plus:PSRAM=opi,FlashSize=16M,PartitionScheme=app3M_fat9M_16MB" -p <port> <sketch_dir>
```

Verified memory: 16 MB flash, 8 MB PSRAM, 512 KB SRAM (~330 KB usable heap).
The config above gives 3 MB app + 9.9 MB FATFS for data (e.g. ~10 native-format slides).

Gotchas (learned the hard way):

- The board definition's **defaults are inconsistent**: FlashSize defaults to 8M while
  PartitionScheme defaults to a 16 MB layout -> boot loop (`Failed to verify partition
  table`). The chip is physically 16 MB; always pass `FlashSize=16M` together with a
  16 MB partition scheme (or, if staying at 8 MB, `PartitionScheme=default_8MB`).
- **PSRAM must be `opi`** — the 1200x1600 framebuffer doesn't fit internal RAM.
- The board enumerates on USB only after the EE02 power switch is ON; press reset if
  it shows `Device Descriptor Request Failed`.
- In colorful-ePaper mode Seeed_GFX redefines colors as 4-bit codes:
  `TFT_BLACK=0xF, TFT_WHITE=0x0, TFT_GREEN=0x2, TFT_YELLOW=0xB, TFT_BLUE=0xD, TFT_RED=0x6`.
  `pushImage` on the 4-bit framebuffer expects **packed nibble data** (2 px/byte,
  high nibble = left pixel), NOT RGB565 — 960 kB per full frame.
- Opening the serial port resets the board (native USB CDC), which re-runs the
  sketch and triggers another full refresh.
