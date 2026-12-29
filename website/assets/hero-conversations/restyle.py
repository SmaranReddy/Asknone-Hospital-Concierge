"""New outfit + studio background for each avatar, keeping the person's real face (and head covering) untouched.
Inpaints everything outside a head mask with a local Stable Diffusion inpainting model, then pastes the original head back.
    sdvenv/bin/python restyle.py AV_DIR name [name...]      (reads src_/mask_/face_ files written by segment)"""
import json, sys
import numpy as np
import torch
from PIL import Image, ImageDraw, ImageFilter
from diffusers import AutoPipelineForInpainting

D = sys.argv[1]
N = 512
NEG = ("phone, smartphone, telephone, hand, hands, fingers, holding, raised arm, text, watermark, logo, cartoon, illustration, painting, 3d render, "
       "deformed, disfigured, blurry, lowres, extra limbs, harsh shadows, busy background")
# head ellipse in face-heights relative to the Vision face box: centre-x shift, centre-y, radius-x, radius-y
# plus the crop: side and top margin in face-heights, the prompt, and a seed
P = {
    "aisha": dict(e=(0.0, 0.38, 0.66, 0.80), side=2.9, top=0.85, seed=11, cut=(-2, 0.12, 0.24, 3), cut2=(-2, 0.55, 0.5, 3),
                  p="professional studio headshot portrait of a young woman wearing a light blue and white hijab and a tailored navy blazer "
                    "over a white blouse, plain soft warm-grey studio backdrop, soft diffused key light, photorealistic, sharp focus, 85mm"),
    "mariam": dict(e=(0.0, 0.36, 0.70, 0.82), side=2.9, top=0.85, seed=12,
                   p="professional studio headshot portrait of a woman wearing a rust and brown patterned hijab and a tailored charcoal grey blazer, "
                     "plain soft beige studio backdrop, soft diffused key light, photorealistic, sharp focus, 85mm"),
    "harpreet": dict(e=(0.0, 0.22, 0.70, 0.98), side=3.0, top=1.0, seed=13, cut=(-2, 0.1, 0.06, 3),
                     p="professional studio headshot portrait of a smiling Sikh man with a navy blue turban and beard, wearing a crisp white shirt "
                       "and a charcoal suit jacket, plain soft light-grey studio backdrop, soft diffused key light, photorealistic, sharp focus, 85mm"),
    "karim": dict(e=(0.0, 0.36, 0.62, 0.84), side=3.0, top=0.9, seed=14,
                  p="professional studio headshot portrait of a man wearing a light grey suit jacket and an open-collar white shirt, "
                    "plain soft blue-grey studio backdrop, soft diffused key light, photorealistic, sharp focus, 85mm"),
    "ravi": dict(e=(0.05, 0.28, 0.80, 0.98), side=3.0, top=1.0, seed=15, cut=(-2, -0.2, 0.3, 3),
                 p="professional studio headshot portrait of a smiling man wearing a dark green crew-neck sweater, "
                   "plain soft sage-grey studio backdrop, soft diffused key light, photorealistic, sharp focus, 85mm"),
}

pipe = AutoPipelineForInpainting.from_pretrained("Lykon/dreamshaper-8-inpainting", torch_dtype=torch.float16, variant="fp16").to("mps")
pipe.set_progress_bar_config(disable=True)


def run(arg):
    name, _, seed = arg.partition(":")
    c = dict(P[name]); c["seed"] = int(seed) if seed else c["seed"]
    im = Image.open(f"{D}/src_{name}.png").convert("RGB")
    person = Image.open(f"{D}/mask_{name}.png").convert("L").resize(im.size)
    f = json.load(open(f"{D}/face_{name}.json"))
    fh, cx = f["h"], f["x"] + f["w"] / 2
    side = fh * c["side"]
    x0, y0 = cx - side / 2, f["y"] - fh * c["top"]
    box = tuple(int(v) for v in (x0, y0, x0 + side, y0 + side))
    # keep = head ellipse AND person (so the old background next to the head is repainted too)
    keep = Image.new("L", im.size, 0)
    dx, cy, rx, ry = c["e"]
    ex, ey = cx + dx * fh, f["y"] + cy * fh
    ImageDraw.Draw(keep).ellipse((ex - rx * fh, ey - ry * fh, ex + rx * fh, ey + ry * fh), fill=255)
    if "cut" in c:   # hand + phone beside the face: repaint it (x0, y0, x1, y1 in face-heights from the face box's top-left)
        a, b, x1, y1 = c["cut"]
        ImageDraw.Draw(keep).rectangle((f["x"] + a * fh, f["y"] + b * fh, f["x"] + x1 * fh, f["y"] + y1 * fh), fill=0)
    if "cut2" in c:
        a, b, x1, y1 = c["cut2"]
        ImageDraw.Draw(keep).rectangle((f["x"] + a * fh, f["y"] + b * fh, f["x"] + x1 * fh, f["y"] + y1 * fh), fill=0)
    keep = Image.fromarray(np.minimum(np.asarray(keep), np.asarray(person)))
    crop = im.crop(box).resize((N, N), Image.LANCZOS)          # outside the frame comes in black; it is repainted anyway
    k = keep.crop(box).resize((N, N), Image.LANCZOS)
    paint = Image.fromarray(255 - np.asarray(k.filter(ImageFilter.MinFilter(9)))).filter(ImageFilter.GaussianBlur(4))
    g = torch.Generator("cpu").manual_seed(c["seed"])
    out = pipe(prompt=c["p"], negative_prompt=NEG, image=crop, mask_image=paint, width=N, height=N,
               num_inference_steps=40, guidance_scale=7.0, strength=1.0, generator=g).images[0]
    soft = k.filter(ImageFilter.MinFilter(5)).filter(ImageFilter.GaussianBlur(3))   # paste the real head back with a soft edge
    final = Image.composite(crop, out, soft)
    final.save(f"{D}/gen_{name}{seed and '_' + seed}.png")
    paint.save(f"{D}/paint_{name}.png")
    return final


names = sys.argv[2:]
tiles = [run(n) for n in names]
sheet = Image.new("RGB", (256 * len(tiles), 256), "white")
for i, t in enumerate(tiles):
    sheet.paste(t.resize((256, 256), Image.LANCZOS), (i * 256, 0))
sheet.save(f"{D}/gen_sheet.jpg", quality=88)
print("done", names)
