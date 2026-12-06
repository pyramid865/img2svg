# -*- coding: utf-8 -*-
"""用 resvg 把多份 SVG 渲染后裁同一区域，拼成放大对比图。"""
import io
import sys
from pathlib import Path

import resvg_py

from PIL import Image, ImageDraw, ImageFont
_CN_FONT = ImageFont.truetype("C:/Windows/Fonts/msyhbd.ttc", 18)

D = Path(r"F:/DSH-Work/workspace/img2svg/_dev")
ITEMS = [
    ("阶段C 圆弧加笔画最终", D / "v8_stage_c/p5_refit_line.svg"),
    ("阶段B 关模糊无笔画", D / "v8_stage_b/p5_noblur.svg"),
    ("正式版 v7.33", D / "库洛嘉年华/p5-v733.svg"),
    ("嘻嘻宝 标杆", D / "库洛嘉年华/p5-ref.svg"),
]
X0, Y0, CW, CH = 1800, 1000, 500, 500
OUT_SIZE = 420
SCALE = 1.0

out = Image.new("RGB", (OUT_SIZE * len(ITEMS), OUT_SIZE + 34), "white")
draw = ImageDraw.Draw(out)
for i, (name, path) in enumerate(ITEMS):
    data = resvg_py.svg_to_bytes(svg_path=str(path), background="#ffffff")
    im = Image.open(io.BytesIO(data)).convert("RGB")
    print(name, "rendered", im.size)
    # 嘻嘻宝 viewBox 是 2184×1439，同区域按比例换算
    sx, sy = im.width / 2623.0, im.height / 1728.0
    box = (int(X0 * sx), int(Y0 * sy), int((X0 + CW) * sx), int((Y0 + CH) * sy))
    crop = im.crop(box).resize((OUT_SIZE, OUT_SIZE), Image.LANCZOS)
    out.paste(crop, (i * OUT_SIZE, 34))
    draw.text((i * OUT_SIZE + 8, 6), name, fill="#1a1a1a", font=_CN_FONT)
dest = D / "v8_stage_c/compare_stage_c_p5.png"
out.save(dest)
print("saved", dest)
