"""Studio-style profile picture from a video frame: person cut out (Vision mask), placed on a soft studio backdrop,
framed head-and-shoulders, lightly graded and sharpened.  python -I portrait.py DIR name [name...]"""
import json, sys
import numpy as np
from PIL import Image, ImageFilter, ImageEnhance, ImageOps

D = sys.argv[1]
OUT = 320
# per person: extra headroom (in face heights) for hijab / turban, and a backdrop tint (inner, outer)
TUNE = {"aisha": 0.42, "mariam": 0.45, "harpreet": 0.6, "karim": 0.68, "ravi": 0.58}
BACK = ((236, 233, 227), (196, 204, 199))   # warm studio grey fading to a soft sage at the edges


def backdrop(n):
    y, x = np.mgrid[0:n, 0:n] / (n - 1)
    r = np.clip(np.sqrt((x - .5) ** 2 + (y - .42) ** 2) / .75, 0, 1)[..., None]
    a, b = np.array(BACK[0], float), np.array(BACK[1], float)
    return Image.fromarray((a * (1 - r) + b * r).astype(np.uint8))


def make(name):
    im = Image.open(f"{D}/src_{name}.png").convert("RGB")
    mask = Image.open(f"{D}/mask_{name}.png").convert("L").resize(im.size)
    f = json.load(open(f"{D}/face_{name}.json"))
    # tidy the mask: drop the faint halo, then soften the edge
    m = np.asarray(mask, float) / 255
    m = np.clip((m - .35) / .4, 0, 1)
    mask = Image.fromarray((m * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(1.6))

    # light grade on the subject only
    subj = ImageOps.autocontrast(im, cutoff=0.5)
    subj = ImageEnhance.Brightness(subj).enhance(1.06)
    subj = ImageEnhance.Color(subj).enhance(1.05)
    subj = subj.filter(ImageFilter.UnsharpMask(radius=2, percent=60, threshold=2))

    cx, fh = f["x"] + f["w"] / 2, f["h"]
    W, H = im.size
    side = min(fh * 1.95, H * 0.98)
    top = min(max(f["y"] - fh * TUNE[name], 0), H - side)   # keep the square inside the frame so nothing is cut flat
    cx = min(max(cx, side / 2), W - side / 2)
    box = (int(cx - side / 2), int(top), int(cx + side / 2), int(top + side))
    subj, mask = subj.crop(box), mask.crop(box)            # crop() pads outside the frame with black / transparent
    subj, mask = subj.resize((OUT, OUT), Image.LANCZOS), mask.resize((OUT, OUT), Image.LANCZOS)
    bg = backdrop(OUT)
    out = Image.composite(subj, bg, mask)
    # gentle vignette for depth
    y, x = np.mgrid[0:OUT, 0:OUT] / (OUT - 1)
    v = 1 - 0.12 * np.clip(np.sqrt((x - .5) ** 2 + (y - .45) ** 2) / .7, 0, 1) ** 2
    out = Image.fromarray(np.clip(np.asarray(out, float) * v[..., None], 0, 255).astype(np.uint8))
    out.save(f"{D}/pro_{name}.jpg", quality=90)
    return out


names = sys.argv[2:]
tiles = [make(n) for n in names]
sheet = Image.new("RGB", (OUT * len(tiles), OUT), "white")
for i, t in enumerate(tiles):
    sheet.paste(t, (i * OUT, 0))
sheet.save(f"{D}/pro_sheet.jpg", quality=88)
