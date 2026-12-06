# -*- coding: utf-8 -*-
"""对比：确定性描摹器（1倍/2倍超采样） vs v9现状 vs 嘻嘻宝。
"""
import io
import os
import sys
from pathlib import Path

import resvg_py
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import q2_trace                       # noqa: E402

SRC = r"C:/Users/ASUS/Desktop/转SVG/2880px-库洛游戏嘉年华-开幕.jpg"
XIXI = r"F:/DSH-Work/workspace/img2svg/_dev/库洛嘉年华/ref.svg"
SRC_W, SRC_H = 2880.0, 1620.0
FONT = ImageFont.truetype("C:/Windows/Fonts/msyhbd.ttc", 24)

for tag, scale in [("Q1", 1), ("Q2", 2)]:
    dst = HERE / ("%s.svg" % tag)
    r = q2_trace.trace_image(SRC, dst, colors=160, scale=scale, eps=0.9)
    print(tag, "色%d 路径%d %.2fMB %.0fs" % (r["colors"], r["paths"],
                                             r["bytes"] / 1048576.0, r["seconds"]))


def R(p):
    d = resvg_py.svg_to_bytes(svg_path=str(p), background="#ffffff")
    return Image.open(io.BytesIO(d)).convert("RGB")


src_im = Image.open(SRC).convert("RGB")
cols = [("原图", src_im),
        ("Q1 确定性描摹1倍", R(HERE / "Q1.svg")),
        ("Q2 确定性描摹2倍", R(HERE / "Q2.svg")),
        ("v9现状（降色160）", R(HERE / "v0_raw.svg")),
        ("嘻嘻宝", R(XIXI))]

regions = [("眼睛特写", 1690, 560, 110, 80, 6), ("脸部", 1500, 380, 190, 190, 3)]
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
LEFT, HH = 140, 48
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
out.save(HERE / "Q2_grid.png")
print("saved", out.size)
