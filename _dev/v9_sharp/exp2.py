# -*- coding: utf-8 -*-
"""实验2：先「逐像素限色到160（OKLab、保肤色）」再描摹，看能不能既有大色块干净、
边界又利落，且不发白 / 不糊小饰件。

对照列：A 现状(v9全色描摹+SVG降色) / E1 限色160+碎点4 / E2 限色160+碎点8 / 嘻嘻宝
"""
import io
import os
import re
import sys
from pathlib import Path

import resvg_py
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "_dev" / "v8_truth"))
import quant_svg                      # noqa: E402

SRC = r"C:/Users/ASUS/Desktop/转SVG/2880px-库洛游戏嘉年华-开幕.jpg"
XIXI = r"F:/DSH-Work/workspace/img2svg/_dev/库洛嘉年华/ref.svg"
SRC_W, SRC_H = 2880.0, 1620.0

VARIANTS = [
    ("E1 限色160·碎点4", dict(colors=160, speckle=4, prefilter=9, chroma=0.2)),
    ("E2 限色160·碎点8", dict(colors=160, speckle=8, prefilter=9, chroma=0.2)),
]

REGIONS = [
    ("眼睛/镜框", 1670, 520, 130, 110),
    ("发丝与背景边界", 1610, 300, 130, 110),
    ("黑带白饰（小面积）", 1470, 740, 130, 110),
]
FONT = ImageFont.truetype("C:/Windows/Fonts/msyhbd.ttc", 20)


def R(p):
    d = resvg_py.svg_to_bytes(svg_path=str(p), background="#ffffff")
    return Image.open(io.BytesIO(d)).convert("RGB")


def main():
    bgr = quant_svg._read_bgr(SRC)
    outs = [("A 现状（v9 降色160）", HERE / "v0_raw.svg")]
    for tag, c in VARIANTS:
        dst = HERE / ("%s.svg" % tag.split()[0])
        q, n, pal = quant_svg.quantize(bgr, c["colors"], 0.5, return_palette=True,
                                       prefilter=c["prefilter"], chroma_boost=c["chroma"])
        quant_svg.trace(q, str(dst), speckle=c["speckle"], color_precision=8,
                        layer_diff=2, palette_rgb=pal)
        txt = dst.read_text(encoding="utf-8", errors="ignore")
        fills = set(re.findall(r'fill="(#[0-9a-fA-F]{3,6})"', txt))
        print("%s: 像素色%d SVG色%d 路径%d 体积%.1fMB"
              % (tag, n, len(fills), txt.count("<path"), os.path.getsize(dst) / 1048576.0))
        outs.append((tag, dst))
    outs.append(("嘻嘻宝", XIXI))

    cache = [(n, R(p)) for n, p in outs]
    k = 4
    rows = []
    for title, x0, y0, w, h in REGIONS:
        cells = []
        for n, im in cache:
            sx, sy = im.width / SRC_W, im.height / SRC_H
            box = (int(x0 * sx), int(y0 * sy), int((x0 + w) * sx), int((y0 + h) * sy))
            cells.append(im.crop(box).resize((w * k, h * k), Image.LANCZOS))
        rows.append((title, cells))
    cw, ch = rows[0][1][0].size
    LEFT, HH = 200, 46
    out = Image.new("RGB", (LEFT + cw * len(cache), HH + (ch + 12) * len(rows) + 8), "white")
    dr = ImageDraw.Draw(out)
    for i, (n, _) in enumerate(cache):
        tw = dr.textlength(n, font=FONT)
        dr.text((LEFT + i * cw + (cw - tw) / 2, 12), n, fill="#1a1a1a", font=FONT)
    for r, (title, cells) in enumerate(rows):
        y = HH + r * (ch + 12)
        dr.text((8, y + 8), title, fill="#1a1a1a", font=FONT)
        for i, c in enumerate(cells):
            out.paste(c, (LEFT + i * cw, y))
        if r:
            dr.line([(0, y - 6), (out.width, y - 6)], fill="#c8c8c8", width=2)
    for i in range(1, len(cache)):
        dr.line([(LEFT + i * cw, HH - 6), (LEFT + i * cw, out.height)], fill="#c8c8c8", width=2)
    out.save(HERE / "EXP2_grid.png")
    print("saved", out.size)


if __name__ == "__main__":
    main()
