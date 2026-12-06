# -*- coding: utf-8 -*-
"""对比：均值漂移压平 + 确定性描摹，三档强度，vs 原图 / Q2 / 嘻嘻宝。"""
import io
import sys
from pathlib import Path

import resvg_py
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import q2_trace                       # noqa: E402

SRC = r"C:/Users/ASUS/Desktop/转SVG/2880px-库洛游戏嘉年华-开幕.jpg"
XIXI = r"F:/DSH-Work/workspace/img2svg/_dev/库洛嘉年华/ref.svg"
FONT = ImageFont.truetype("C:/Windows/Fonts/msyhbd.ttc", 24)

VARIANTS = [
    ("P1 均值漂移轻(6,18)", dict(ms_sp=6, ms_sr=18, merge_min_area=0)),
    ("P2 均值漂移中(10,25)", dict(ms_sp=10, ms_sr=25, merge_min_area=0)),
    ("P3 漂移中+合并20", dict(ms_sp=10, ms_sr=25, merge_min_area=20)),
]
for tag, kw in VARIANTS:
    dst = HERE / ("%s.svg" % tag.split()[0])
    r = q2_trace.trace_image(SRC, dst, colors=160, scale=2, eps=0.9, **kw)
    print(tag, "色%d %.2fMB %.0fs" % (r["colors"], r["bytes"] / 1048576.0, r["seconds"]))


def R(p):
    d = resvg_py.svg_to_bytes(svg_path=str(p), background="#ffffff")
    return Image.open(io.BytesIO(d)).convert("RGB")


src_im = Image.open(SRC).convert("RGB")
cols = [("原图", src_im), ("Q2 无漂移", R(HERE / "Q2.svg")),
        ("P1 漂移轻", R(HERE / "P1.svg")), ("P2 漂移中", R(HERE / "P2.svg")),
        ("P3 漂移+合并", R(HERE / "P3.svg")), ("嘻嘻宝", R(XIXI))]

regions = [("脸部 3倍", 1500, 380, 190, 190, 3), ("眼睛 8倍", 1690, 560, 105, 78, 8)]
rows = []
for title, x0, y0, w, h, k in regions:
    cells = []
    for name, im in cols:
        sx, sy = im.width / 2880.0, im.height / 1620.0
        box = (int(x0 * sx), int(y0 * sy), int((x0 + w) * sx), int((y0 + h) * sy))
        cells.append(im.crop(box).resize((w * k, h * k), Image.LANCZOS))
    rows.append((title, cells))
cw = max(c[0].width for _, c in rows)
ch = max(c[0].height for _, c in rows)
out = Image.new("RGB", (cw * len(cols), (ch + 12) * len(rows) + 48), "white")
dr = ImageDraw.Draw(out)
for i, (name, _) in enumerate(cols):
    tw = dr.textlength(name, font=FONT)
    dr.text((i * cw + (cw - tw) / 2, 12), name, fill="#1a1a1a", font=FONT)
for r, (title, cells) in enumerate(rows):
    y = 48 + r * (ch + 12)
    for i, c in enumerate(cells):
        out.paste(c, (i * cw, y))
for i in range(1, len(cols)):
    dr.line([(i * cw, 40), (i * cw, out.height)], fill="#c8c8c8", width=2)
out.save(HERE / "P_grid.png")
print("saved", out.size)
