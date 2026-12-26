"""Shared rendering pipeline: PIL image -> packed 4-bit frame for the
Seeed 13.3" Spectra 6 panel (1200x1600) driven by Seeed_GFX.

Frame format: 2 px/byte, high nibble = left pixel, nibble codes below.
"""
import hashlib
import os

from PIL import Image, ImageDraw, ImageFont, ImageOps

PANEL_W, PANEL_H = 1200, 1600

# RGB used for dithering -> Seeed_GFX colorful-mode framebuffer nibble
PALETTE = [
    ((0, 0, 0), 0xF),        # black
    ((255, 255, 255), 0x0),  # white
    ((255, 0, 0), 0x6),      # red
    ((0, 255, 0), 0x2),      # green
    ((0, 0, 255), 0xD),      # blue
    ((255, 255, 0), 0xB),    # yellow
]

BLACK, WHITE, RED, GREEN, BLUE, YELLOW = (c for c, _ in PALETTE)

_FONT_CANDIDATES = [
    # Linux
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    # Windows (dev)
    "C:/Windows/Fonts/segoeui.ttf",
    "C:/Windows/Fonts/arial.ttf",
]
_BOLD_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "C:/Windows/Fonts/segoeuib.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
]


def _first_font(candidates):
    for p in candidates:
        if os.path.exists(p):
            return p
    return None


def font(size, bold=False):
    path = _first_font(_BOLD_CANDIDATES if bold else _FONT_CANDIDATES)
    if path:
        return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def new_canvas(color=WHITE):
    img = Image.new("RGB", (PANEL_W, PANEL_H), color)
    return img, ImageDraw.Draw(img)


def fit_panel(img, rotate_landscape=True, turns=None):
    """EXIF-rotate, center-crop and resize a photo to fill the panel.
    turns: clockwise quarter-turns chosen by the user; None keeps the
    automatic choice (a landscape photo is turned to fill the panel)."""
    img = ImageOps.exif_transpose(img).convert("RGB")
    if turns is not None:
        if turns % 4:
            img = img.rotate(-90 * (turns % 4), expand=True)
    elif rotate_landscape and img.width > img.height:
        img = img.rotate(90, expand=True)
    target = PANEL_W / PANEL_H
    if img.width / img.height > target:
        w = int(img.height * target)
        img = img.crop(((img.width - w) // 2, 0, (img.width + w) // 2, img.height))
    else:
        h = int(img.width / target)
        img = img.crop((0, (img.height - h) // 2, img.width, (img.height + h) // 2))
    return img.resize((PANEL_W, PANEL_H), Image.LANCZOS)


def dither(img):
    pal = Image.new("P", (1, 1))
    flat = []
    for rgb, _ in PALETTE:
        flat += list(rgb)
    flat += [0, 0, 0] * (256 - len(PALETTE))
    pal.putpalette(flat)
    return img.convert("RGB").quantize(palette=pal, dither=Image.Dither.FLOYDSTEINBERG)


# palette index -> panel nibble code, as a 256-byte translate table (C speed)
_INK_TABLE = bytes([c for _, c in PALETTE] + [0x0] * 250)


def pack_quantized(q):
    """Quantized ('P' mode) image -> 960000 bytes of packed 4-bit panel data."""
    mapped = q.tobytes().translate(_INK_TABLE)
    try:
        import numpy as np
        a = np.frombuffer(mapped, dtype=np.uint8)
        return ((a[0::2] << 4) | a[1::2]).astype(np.uint8).tobytes()
    except ImportError:
        it = iter(mapped)
        return bytes((hi << 4) | lo for hi, lo in zip(it, it))


def pack(img):
    """PIL image -> 960000 bytes of packed 4-bit panel data."""
    return pack_quantized(dither(img))


def frame_etag(data: bytes) -> str:
    return hashlib.sha1(data).hexdigest()[:16]


def preview_jpeg(q, size=(720, 960), quality=88):
    """Dithered frame -> viewing-distance preview.

    Lanczos downscaling averages the dither speckle back into smooth tones,
    which is what the eye does with the real panel from across the room.
    Serving the raw 1200x1600 dither would alias into chunky noise when the
    browser squeezes it into a ~350px bezel."""
    import io
    img = q.convert("RGB").resize(size, Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def wrap_text(draw, text, fnt, max_width):
    """Greedy word wrap; returns list of lines."""
    lines = []
    for para in text.split("\n"):
        words = para.split()
        if not words:
            lines.append("")
            continue
        cur = words[0]
        for w in words[1:]:
            trial = cur + " " + w
            if draw.textlength(trial, font=fnt) <= max_width:
                cur = trial
            else:
                lines.append(cur)
                cur = w
        lines.append(cur)
    return lines
