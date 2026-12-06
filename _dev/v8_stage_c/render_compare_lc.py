# -*- coding: utf-8 -*-
"""库洛：同区域放大四列对比图。"""
import io
from pathlib import Path

import resvg_py

from PIL import Image, ImageDraw, ImageFont
_CN_FONT = ImageFont.truetype("C:/Windows/Fonts/msyhbd.ttc", 18)

D = Path(r"F:/DSH-Work/workspace/img2svg/_dev")
ITEMS = [
    ("阶段C 保守圆弧", D / "v8_stage_c/lc_refit_cons.svg"),
    ("阶段B 关模糊", D / "v8_stage_b/lc_noblur.svg"),
    ("正式版 v7.33", D / "库洛嘉年华/v733-库洛.svg"),
    ("嘻嘻宝 标杆", D / "库洛嘉年华/ref.svg"),
]
X0, Y0, CW, CH = 1000, 400, 600, 600
OUT = 420

out = Image.new("RGB", (OUT * len(ITEMS), OUT + 34), "white")
draw = ImageDraw.Draw(out)
for i, (name, path) in enumerate(ITEMS):
    data = resvg_py.svg_to_bytes(svg_path=str(path), background="#ffffff")
    im = Image.open(io.BytesIO(data)).convert("RGB")
    print(name, im.size)
    sx, sy = im.width / 2880.0, im.height / 1620.0
    box = (int(X0 * sx), int(Y0 * sy), int((X0 + CW) * sx), int((Y0 + CH) * sy))
    crop = im.crop(box).resize((OUT, OUT), Image.LANCZOS)
    out.paste(crop, (i * OUT, 34))
    draw.text((i * OUT + 8, 6), name, fill="#1a1a1a", font=_CN_FONT)
dest = D / "v8_stage_c/compare_stage_c_lc.png"
out.save(dest)
print("saved", dest)
