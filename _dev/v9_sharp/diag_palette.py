# -*- coding: utf-8 -*-
"""诊断：限色这一步本身有没有把眼睛/睫毛的黑白对比洗掉？
输出：原图 / 限色160像素图 / H2描摹结果（限色2倍） / 嘻嘻宝，眼睛区域 8 倍放大。
"""
import io
import sys
from pathlib import Path

import cv2
import numpy as np
import resvg_py
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "_dev" / "v8_truth"))
import quant_svg                      # noqa: E402

SRC = r"C:/Users/ASUS/Desktop/转SVG/2880px-库洛游戏嘉年华-开幕.jpg"
XIXI = r"F:/DSH-Work/workspace/img2svg/_dev/库洛嘉年华/ref.svg"
FONT = ImageFont.truetype("C:/Windows/Fonts/msyhbd.ttc", 22)
SRC_W, SRC_H = 2880.0, 1620.0

bgr = quant_svg._read_bgr(SRC)
q, n, pal = quant_svg.quantize(bgr, 160, 0.5, return_palette=True, prefilter=0, chroma_boost=0.2)
cv2.imencode(".png", q)[1].tofile(str(HERE / "quant160.png"))
print("量化色数", n)

src = Image.open(SRC).convert("RGB")
qim = Image.open(HERE / "quant160.png").convert("RGB")


def R(p):
    d = resvg_py.svg_to_bytes(svg_path=str(p), background="#ffffff")
    return Image.open(io.BytesIO(d)).convert("RGB")


h2 = R(HERE / "H2.svg")
xixi = R(XIXI)

regions = [("眼睛特写", 1690, 560, 110, 80, 8), ("脸部", 1500, 380, 190, 190, 3)]
cells_by_row = []
for title, x0, y0, w, h, k in regions:
    cells = []
    for name, im in [("原图", src), ("限色160像素", qim), ("H2 描摹", h2), ("嘻嘻宝", xixi)]:
        sx, sy = im.width / SRC_W, im.height / SRC_H
        box = (int(x0 * sx), int(y0 * sy), int((x0 + w) * sx), int((y0 + h) * sy))
        cells.append(im.crop(box).resize((w * k, h * k), Image.LANCZOS))
    cells_by_row.append((title, cells))

cw = max(c[0].width for _, c in cells_by_row)
ch = max(c[0].height for _, c in cells_by_row)
LEFT, HH = 170, 46
out = Image.new("RGB", (LEFT + cw * 4, HH + (ch + 12) * len(cells_by_row) + 8), "white")
dr = ImageDraw.Draw(out)
for i, name in enumerate(["原图", "限色160像素", "H2 描摹", "嘻嘻宝"]):
    tw = dr.textlength(name, font=FONT)
    dr.text((LEFT + i * cw + (cw - tw) / 2, 12), name, fill="#1a1a1a", font=FONT)
for r, (title, cells) in enumerate(cells_by_row):
    y = HH + r * (ch + 12)
    dr.text((8, y + 8), title, fill="#1a1a1a", font=FONT)
    for i, c in enumerate(cells):
        out.paste(c, (LEFT + i * cw, y))
for i in range(1, 4):
    dr.line([(LEFT + i * cw, HH - 6), (LEFT + i * cw, out.height)], fill="#c8c8c8", width=2)
out.save(HERE / "DIAG_palette.png")
print("saved", out.size)
