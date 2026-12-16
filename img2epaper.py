"""Convert an image (or a generated test scene) to a Seeed_GFX 4-bit packed
header for the 13.3" Spectra 6 panel (1200x1600, 6 colors).

Usage:
  python img2epaper.py --generate eink_photo/image.h      # built-in sunset test scene
  python img2epaper.py path/to/photo.jpg eink_photo/image.h

The output array is packed 2 pixels/byte (high nibble = left pixel) using the
Seeed_GFX colorful-ePaper nibble codes, ready for:
  epaper.pushImage(0, 0, 1200, 1600, (uint16_t*)gImage_photo);
A dithered preview PNG is written next to the header.
"""
import argparse
import math
import os

from PIL import Image, ImageDraw

PANEL_W, PANEL_H = 1200, 1600

# RGB used for dithering -> Seeed_GFX 4-bit framebuffer code (colorful mode)
PALETTE = [
    ((0, 0, 0), 0xF),        # TFT_BLACK
    ((255, 255, 255), 0x0),  # TFT_WHITE
    ((255, 0, 0), 0x6),      # TFT_RED
    ((0, 255, 0), 0x2),      # TFT_GREEN
    ((0, 0, 255), 0xD),      # TFT_BLUE
    ((255, 255, 0), 0xB),    # TFT_YELLOW
]


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def gradient_rows(draw, x0, x1, y0, y1, stops):
    """Vertical multi-stop gradient drawn as 1px lines."""
    n = y1 - y0
    for i in range(n):
        t = i / max(1, n - 1)
        seg = min(int(t * (len(stops) - 1)), len(stops) - 2)
        local = t * (len(stops) - 1) - seg
        draw.line([(x0, y0 + i), (x1, y0 + i)], fill=lerp(stops[seg], stops[seg + 1], local))


def generate_scene():
    """Sunset over the sea: smooth gradients, the worst case for 6 colors."""
    img = Image.new('RGB', (PANEL_W, PANEL_H))
    d = ImageDraw.Draw(img)

    horizon = 950
    # sky: deep blue -> purple -> red -> orange -> yellow near horizon
    gradient_rows(d, 0, PANEL_W, 0, horizon,
                  [(10, 15, 60), (60, 25, 90), (160, 40, 70),
                   (230, 90, 40), (250, 190, 70)])
    # sun with glow rings
    sun = (600, horizon - 160)
    for r, c in [(190, (250, 210, 90)), (150, (252, 225, 110)), (110, (255, 240, 150))]:
        d.ellipse([sun[0] - r, sun[1] - r, sun[0] + r, sun[1] + r], fill=c)
    # birds
    for bx, by, s in [(300, 300, 22), (390, 350, 16), (820, 260, 20), (900, 320, 14)]:
        d.arc([bx - s, by - s // 2, bx, by + s // 2], 200, 340, fill=(20, 15, 40), width=4)
        d.arc([bx, by - s // 2, bx + s, by + s // 2], 200, 340, fill=(20, 15, 40), width=4)
    # mountain silhouettes
    far = [(0, horizon)]
    for x in range(0, PANEL_W + 1, 60):
        far.append((x, horizon - 120 - 70 * math.sin(x / 170.0) - 40 * math.sin(x / 63.0)))
    far += [(PANEL_W, horizon)]
    d.polygon(far, fill=(70, 30, 75))
    near = [(0, horizon)]
    for x in range(0, PANEL_W + 1, 60):
        near.append((x, horizon - 40 - 60 * math.sin(x / 110.0 + 2) - 30 * math.sin(x / 47.0)))
    near += [(PANEL_W, horizon)]
    d.polygon(near, fill=(30, 12, 40))
    # sea: warm reflection fading to dark blue
    gradient_rows(d, 0, PANEL_W, horizon, 1400,
                  [(240, 150, 60), (150, 60, 70), (40, 30, 90), (12, 18, 55)])
    # sun reflection streaks
    for i in range(28):
        y = horizon + 8 + i * 12
        w = max(20, 240 - i * 7)
        d.ellipse([sun[0] - w, y, sun[0] + w, y + 5], fill=lerp((250, 210, 100), (150, 60, 70), i / 28))
    # test strips at the bottom: gray ramp + hue ramp
    for x in range(PANEL_W):
        g = int(255 * x / (PANEL_W - 1))
        d.line([(x, 1420), (x, 1508)], fill=(g, g, g))
        h = x / (PANEL_W - 1) * 6.0
        i = int(h) % 6
        f = h - int(h)
        v, p, q_, t = 255, 0, int(255 * (1 - f)), int(255 * f)
        rgb = [(v, t, p), (q_, v, p), (p, v, t), (p, q_, v), (t, p, v), (v, p, q_)][i]
        d.line([(x, 1512), (x, 1600)], fill=rgb)
    return img


def fit_panel(img):
    """EXIF-rotate, then center-crop/resize to 1200x1600 portrait."""
    from PIL import ImageOps
    img = ImageOps.exif_transpose(img).convert('RGB')
    if img.width > img.height:  # landscape source: rotate to fill portrait buffer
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
    pal = Image.new('P', (1, 1))
    flat = []
    for rgb, _ in PALETTE:
        flat += list(rgb)
    flat += [0, 0, 0] * (256 - len(PALETTE))
    pal.putpalette(flat)
    return img.quantize(palette=pal, dither=Image.Dither.FLOYDSTEINBERG)


def write_header(q, out_path, name='gImage_photo'):
    codes = [c for _, c in PALETTE]
    px = q.load()
    data = bytearray()
    for y in range(PANEL_H):
        for x in range(0, PANEL_W, 2):
            hi = codes[px[x, y]] if px[x, y] < 6 else 0x0
            lo = codes[px[x + 1, y]] if px[x + 1, y] < 6 else 0x0
            data.append((hi << 4) | lo)
    with open(out_path, 'w') as f:
        f.write('// Auto-generated by img2epaper.py — 1200x1600, 4-bit packed, 2 px/byte\n')
        f.write('#include <cstdint>\n')
        f.write(f'const uint8_t {name}[{len(data)}] = {{\n')
        for i in range(0, len(data), 32):
            f.write(','.join(f'0x{b:02X}' for b in data[i:i + 32]) + ',\n')
        f.write('};\n')
    return len(data)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('source', nargs='?', help='input image (jpg/png); omit with --generate')
    ap.add_argument('output', help='output .h path')
    ap.add_argument('--generate', action='store_true', help='use the built-in sunset test scene')
    args = ap.parse_args()

    img = generate_scene() if args.generate else fit_panel(Image.open(args.source))
    q = dither(img)
    n = write_header(q, args.output)
    preview = os.path.splitext(args.output)[0] + '_preview.png'
    q.convert('RGB').save(preview)
    print(f'wrote {args.output} ({n} bytes) and {preview}')


if __name__ == '__main__':
    main()
