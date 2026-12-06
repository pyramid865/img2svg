# -*- coding: utf-8 -*-
"""阶段 D 回归核验：正式引擎输出 vs 阶段 C 补遗原型，渲染后做像素级对比。"""
import io
import sys
from pathlib import Path

import numpy as np
import resvg_py

from PIL import Image, ImageDraw, ImageFont, ImageChops
_CN_FONT = ImageFont.truetype("C:/Windows/Fonts/msyhbd.ttc", 18)

D = Path(r"F:/DSH-Work/workspace/img2svg/_dev")

PAIRS = [
    ("P5", D / "v8_stage_d/p5_v8engine.svg", D / "v8_stage_c/p5_auto_final_line.svg",
     3072, 4096, 1100, 1500, 700, 700),
    ("库洛", D / "v8_stage_d/lc_v8engine.svg", D / "v8_stage_c/lc_auto_final_line.svg",
     2880, 1620, 1000, 400, 600, 600),
]


def render(path, ow, oh):
    data = resvg_py.svg_to_bytes(svg_path=str(path), background="#ffffff")
    return Image.open(io.BytesIO(data)).convert("RGB")


for name, eng, proto, ow, oh, x0, y0, cw, ch in PAIRS:
    a = render(eng, ow, oh)
    b = render(proto, ow, oh)
    print(f"\n=== {name} ===")
    print(f"正式引擎尺寸 {a.size}  原型尺寸 {b.size}")
    if a.size != b.size:
        print("  尺寸不同，跳过全图像素对比")
        continue
    diff = np.asarray(ImageChops.difference(a, b)).astype(np.int16)
    print(f"  全图平均像素差: {diff.mean():.3f}  最大差: {diff.max()}  "
          f"不同像素占比: {(diff.max(2) > 8).mean()*100:.3f}%")
    # 同区域放大并排
    sx, sy = a.width / ow, a.height / oh
    box = (int(x0*sx), int(y0*sy), int((x0+cw)*sx), int((y0+ch)*sy))
    OUT = 420
    canvas = Image.new("RGB", (OUT*3, OUT+34), "white")
    dr = ImageDraw.Draw(canvas)
    for i, (label, im) in enumerate([("正式引擎 v8", a), ("阶段C原型", b),
                                     ("差异(放大10x)", None)]):
        if im is not None:
            crop = im.crop(box).resize((OUT, OUT), Image.LANCZOS)
        else:
            d = np.asarray(ImageChops.difference(a, b).crop(box)).astype(np.int16)
            d = np.clip(d * 10, 0, 255).astype(np.uint8)
            crop = Image.fromarray(d).resize((OUT, OUT), Image.LANCZOS)
        canvas.paste(crop, (i*OUT, 34))
        dr.text((i * OUT + 8, 6), label, fill="#1a1a1a", font=_CN_FONT)
    dest = D / f"v8_stage_d/verify_{name}.png"
    canvas.save(dest)
    print(f"  对比图: {dest}")
