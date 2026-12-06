# -*- coding: utf-8 -*-
"""库洛：自动分档 vs 激进 vs v7.33 vs 嘻嘻宝，同区域放大五列。"""
import io
from pathlib import Path

import resvg_py

from PIL import Image, ImageDraw, ImageFont
_CN_FONT = ImageFont.truetype("C:/Windows/Fonts/msyhbd.ttc", 18)

D = Path(r"F:/DSH-Work/workspace/img2svg/_dev")
ITEMS = [
    ("自动分档(五官保)", D / "v8_stage_c/lc_auto_final_line.svg"),
    ("激进圆弧", D / "v8_stage_c/lc_refit_line.svg"),
    ("保守圆弧", D / "v8_stage_c/lc_refit_cons.svg"),
    ("v7.33", D / "库洛嘉年华/v733-库洛.svg"),
    ("嘻嘻宝", D / "库洛嘉年华/ref.svg"),
]
X0, Y0, CW, CH = 1000, 400, 600, 600
OUT = 380

out = Image.new("RGB", (OUT * len(ITEMS), OUT + 34), "white")
draw = ImageDraw.Draw(out)
for i, (name, path) in enumerate(ITEMS):
    data = resvg_py.svg_to_bytes(svg_path=str(path), background="#ffffff")
    im = Image.open(io.BytesIO(data)).convert("RGB")
    sx, sy = im.width / 2880.0, im.height / 1620.0
    box = (int(X0 * sx), int(Y0 * sy), int((X0 + CW) * sx), int((Y0 + CH) * sy))
    crop = im.crop(box).resize((OUT, OUT), Image.LANCZOS)
    out.paste(crop, (i * OUT, 34))
    draw.text((i * OUT + 8, 6), name, fill="#1a1a1a", font=_CN_FONT)
dest = D / "v8_stage_c/compare_final_lc.png"
out.save(dest)
print("saved", dest)
