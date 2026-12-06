# -*- coding: utf-8 -*-
"""放大探针：原图 / v9降色160 / 嘻嘻宝，三处细节 ×3 列，看清差距到底在哪。"""
import io
import resvg_py
from PIL import Image, ImageDraw, ImageFont

D = "F:/DSH-Work/workspace/img2svg/_dev/v8_truth/"
LC = "C:/Users/ASUS/Desktop/转SVG/2880px-库洛游戏嘉年华-开幕.jpg"
XIXI = "F:/DSH-Work/workspace/img2svg/_dev/库洛嘉年华/ref.svg"
V9 = D + "lc_final160.svg"

FONT = ImageFont.truetype("C:/Windows/Fonts/msyhbd.ttc", 22)
SRC_W, SRC_H = 2880.0, 1620.0

# (标题, x0, y0, w, h, 放大倍数)
REGIONS = [
    ("眼睛（细节/眼线）", 1670, 520, 130, 110, 5),
    ("发丝边缘（色块边界）", 1610, 300, 130, 110, 5),
    ("黑带白饰（小面积对比）", 1470, 740, 130, 110, 5),
]


def R(p):
    d = resvg_py.svg_to_bytes(svg_path=p, background="#ffffff")
    return Image.open(io.BytesIO(d)).convert("RGB")


src = Image.open(LC).convert("RGB")
v9 = R(V9)
xixi = R(XIXI)
print("sizes", src.size, v9.size, xixi.size)

cols = [("原图", src), ("v9 降色160", v9), ("嘻嘻宝", xixi)]
rows = []
for title, x0, y0, w, h, k in REGIONS:
    cells = []
    for name, im in cols:
        sx, sy = im.width / SRC_W, im.height / SRC_H
        box = (int(x0 * sx), int(y0 * sy), int((x0 + w) * sx), int((y0 + h) * sy))
        cells.append(im.crop(box).resize((w * k, h * k), Image.LANCZOS))
    rows.append((title, cells))

cw = max(max(c.width for c in cells) for _, cells in rows)
chh = max(max(c.height for c in cells) for _, cells in rows)
LEFT = 210
HH = 44
out = Image.new("RGB", (LEFT + cw * 3, HH + (chh + 10) * len(rows) + 10), "white")
dr = ImageDraw.Draw(out)
for i, (name, _) in enumerate(cols):
    tw = dr.textlength(name, font=FONT)
    dr.text((LEFT + i * cw + (cw - tw) / 2, 10), name, fill="#1a1a1a", font=FONT)
for r, (title, cells) in enumerate(rows):
    y = HH + r * (chh + 10)
    dr.text((8, y + chh / 2 - 12), title, fill="#1a1a1a", font=FONT)
    for i, c in enumerate(cells):
        out.paste(c, (LEFT + i * cw, y))
    if r:
        dr.line([(0, y - 5), (out.width, y - 5)], fill="#d0d0d0", width=2)
for i in range(1, 3):
    dr.line([(LEFT + i * cw, HH), (LEFT + i * cw, out.height)], fill="#d0d0d0", width=2)
out.save(D + "PROBE_zoom3.png")
print("saved", out.size)
