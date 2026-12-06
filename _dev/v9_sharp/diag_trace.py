# -*- coding: utf-8 -*-
"""诊断2：描摹这一步为什么把眼睛/嘴的对比吃掉？
四个组合：stacked 分层 / cutout 分层 × 吸色板 / 不吸色板，都在同一张限色160图上描（1倍，快）。
"""
import io
import os
import re
import sys
from pathlib import Path

import resvg_py
import vtracer
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "_dev" / "v8_truth"))
import quant_svg                      # noqa: E402

SRC = r"C:/Users/ASUS/Desktop/转SVG/2880px-库洛游戏嘉年华-开幕.jpg"
XIXI = r"F:/DSH-Work/workspace/img2svg/_dev/库洛嘉年华/ref.svg"
SRC_W, SRC_H = 2880.0, 1620.0
FONT = ImageFont.truetype("C:/Windows/Fonts/msyhbd.ttc", 22)

bgr = quant_svg._read_bgr(SRC)
q, n, pal = quant_svg.quantize(bgr, 160, 0.5, return_palette=True, prefilter=0, chroma_boost=0.2)
qpng = str(HERE / "quant160.png")
import cv2
cv2.imencode(".png", q)[1].tofile(qpng)


def trace(dst, hierarchical="stacked", snap=True, mode="spline"):
    vtracer.convert_image_to_svg_py(
        qpng, str(dst), colormode="color", mode=mode, hierarchical=hierarchical,
        filter_speckle=4, color_precision=8, layer_difference=2,
        corner_threshold=30, length_threshold=2.0, splice_threshold=30, path_precision=2)
    if snap:
        quant_svg.snap_colors(str(dst), pal)
    txt = Path(dst).read_text(encoding="utf-8", errors="ignore")
    fills = set(re.findall(r'fill="(#[0-9a-fA-F]{3,6})"', txt))
    print(dst.name, hierarchical, "snap" if snap else "nosnap", "色", len(fills),
          "路径", txt.count("<path"), "%.1fMB" % (os.path.getsize(dst) / 1048576.0))
    return dst


variants = [
    ("stacked·吸色板", trace(HERE / "T1.svg", "stacked", True)),
    ("stacked·不吸色板", trace(HERE / "T2.svg", "stacked", False)),
    ("cutout·吸色板", trace(HERE / "T3.svg", "cutout", True)),
    ("cutout·不吸色板", trace(HERE / "T4.svg", "cutout", False)),
]

src = Image.open(SRC).convert("RGB")
qim = Image.open(qpng).convert("RGB")


def R(p):
    d = resvg_py.svg_to_bytes(svg_path=str(p), background="#ffffff")
    return Image.open(io.BytesIO(d)).convert("RGB")


cols = [("原图", src), ("限色160", qim)] + [(n, R(p)) for n, p in variants] + [("嘻嘻宝", R(XIXI))]
regions = [("眼睛特写", 1690, 560, 110, 80, 7), ("脸部", 1500, 380, 190, 190, 3)]
rows = []
for title, x0, y0, w, h, k in regions:
    cells = []
    for name, im in cols:
        sx, sy = im.width / SRC_W, im.height / SRC_H
        box = (int(x0 * sx), int(y0 * sy), int((x0 + w) * sx), int((y0 + h) * sy))
        cells.append(im.crop(box).resize((w * k, h * k), Image.LANCZOS))
    rows.append((title, cells))
cw = max(c[0].width for _, c in rows)
ch = max(c[0].height for _, c in rows)
LEFT, HH = 150, 46
out = Image.new("RGB", (LEFT + cw * len(cols), HH + (ch + 12) * len(rows) + 8), "white")
dr = ImageDraw.Draw(out)
for i, (name, _) in enumerate(cols):
    tw = dr.textlength(name, font=FONT)
    dr.text((LEFT + i * cw + (cw - tw) / 2, 12), name, fill="#1a1a1a", font=FONT)
for r, (title, cells) in enumerate(rows):
    y = HH + r * (ch + 12)
    dr.text((8, y + 8), title, fill="#1a1a1a", font=FONT)
    for i, c in enumerate(cells):
        out.paste(c, (LEFT + i * cw, y))
for i in range(1, len(cols)):
    dr.line([(LEFT + i * cw, HH - 6), (LEFT + i * cw, out.height)], fill="#c8c8c8", width=2)
out.save(HERE / "DIAG_trace.png")
print("saved", out.size)
