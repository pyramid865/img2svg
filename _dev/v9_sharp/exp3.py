# -*- coding: utf-8 -*-
"""实验3：把边界做「利落」。两个方向分别试，再合起来看。

F1/F2：在 E2（限色160+碎点8）基础上，给每个色块描一圈「自身颜色的暗边」——
        这就是嘻嘻宝那种色块之间有一道细暗线的观感，还能顺手盖住台阶和白针孔。
F3：不加边，只把曲线调得更圆顺（拐角 60 / 最短段 4），看台阶能不能自然消失。
"""
import io
import os
import re
import sys
from pathlib import Path

import numpy as np
import resvg_py
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "_dev" / "v8_truth"))
import quant_svg                      # noqa: E402
import vtracer                        # noqa: E402

SRC = r"C:/Users/ASUS/Desktop/转SVG/2880px-库洛游戏嘉年华-开幕.jpg"
XIXI = r"F:/DSH-Work/workspace/img2svg/_dev/库洛嘉年华/ref.svg"
SRC_W, SRC_H = 2880.0, 1620.0

REGIONS = [
    ("眼睛/镜框", 1670, 520, 130, 110),
    ("发丝与背景边界", 1610, 300, 130, 110),
    ("黑带白饰（小面积）", 1470, 740, 130, 110),
]
FONT = ImageFont.truetype("C:/Windows/Fonts/msyhbd.ttc", 20)


def R(p):
    d = resvg_py.svg_to_bytes(svg_path=str(p), background="#ffffff")
    return Image.open(io.BytesIO(d)).convert("RGB")


def add_self_dark_stroke(svg_path, width=1.0, dark=0.72):
    """给每个 path 加一圈「自己颜色的暗版」描边，形成色块间的细分界线。"""
    txt = open(svg_path, encoding="utf-8", errors="ignore").read()

    def darken(hexs):
        h = hexs.lstrip("#")
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
        return "#%02x%02x%02x" % (int(r * dark), int(g * dark), int(b * dark))

    def repl(m):
        fill = m.group(1)
        return ('fill="%s" stroke="%s" stroke-width="%.2f" stroke-linejoin="round"'
                % (fill, darken(fill), width))

    txt = re.sub(r'fill="(#[0-9a-fA-F]{3,6})"', repl, txt)
    open(svg_path, "w", encoding="utf-8", newline="\n").write(txt)


def trace_with(q, dst, corner=30, length=2.0, palette=None, speckle=8):
    tmp = str(dst) + ".q.png"
    import cv2
    cv2.imencode(".png", q)[1].tofile(tmp)
    vtracer.convert_image_to_svg_py(
        tmp, str(dst), colormode="color", mode="spline", filter_speckle=speckle,
        color_precision=8, layer_difference=2, corner_threshold=corner,
        length_threshold=length, splice_threshold=30, path_precision=2)
    os.remove(tmp)
    if palette is not None:
        quant_svg.snap_colors(str(dst), palette)


def main():
    bgr = quant_svg._read_bgr(SRC)
    q, n, pal = quant_svg.quantize(bgr, 160, 0.5, return_palette=True,
                                   prefilter=9, chroma_boost=0.2)
    print("量化像素色数", n)
    base = HERE / "base160.svg"
    trace_with(q, base, 30, 2.0, pal)

    variants = []
    # F1/F2：同一几何，两种描边粗细
    for tag, w in [("F1 细暗边0.8", 0.8), ("F2 暗边1.5", 1.5)]:
        p = HERE / ("%s.svg" % tag.split()[0])
        p.write_text(base.read_text(encoding="utf-8", errors="ignore"), encoding="utf-8")
        add_self_dark_stroke(p, w)
        variants.append((tag, p))
    # F3：更圆顺的曲线
    p3 = HERE / "F3.svg"
    trace_with(q, p3, 60, 4.0, pal)
    variants.append(("F3 圆顺(拐角60/段4)", p3))

    outs = [("E2 基线（限色160·碎点8）", base)] + variants + [("嘻嘻宝", XIXI)]
    cache = []
    for name, p in outs:
        txt = Path(p).read_text(encoding="utf-8", errors="ignore")
        print(name, "路径", txt.count("<path"), "%.1fMB" % (os.path.getsize(p) / 1048576.0))
        cache.append((name, R(p)))

    k = 4
    rows = []
    for title, x0, y0, w, h in REGIONS:
        cells = []
        for name, im in cache:
            sx, sy = im.width / SRC_W, im.height / SRC_H
            box = (int(x0 * sx), int(y0 * sy), int((x0 + w) * sx), int((y0 + h) * sy))
            cells.append(im.crop(box).resize((w * k, h * k), Image.LANCZOS))
        rows.append((title, cells))
    cw, ch = rows[0][1][0].size
    LEFT, HH = 210, 46
    out = Image.new("RGB", (LEFT + cw * len(cache), HH + (ch + 12) * len(rows) + 8), "white")
    dr = ImageDraw.Draw(out)
    for i, (name, _) in enumerate(cache):
        tw = dr.textlength(name, font=FONT)
        dr.text((LEFT + i * cw + (cw - tw) / 2, 12), name, fill="#1a1a1a", font=FONT)
    for r, (title, cells) in enumerate(rows):
        y = HH + r * (ch + 12)
        dr.text((8, y + 8), title, fill="#1a1a1a", font=FONT)
        for i, c in enumerate(cells):
            out.paste(c, (LEFT + i * cw, y))
        if r:
            dr.line([(0, y - 6), (out.width, y - 6)], fill="#c8c8c8", width=2)
    for i in range(1, len(cache)):
        dr.line([(LEFT + i * cw, HH - 6), (LEFT + i * cw, out.height)], fill="#c8c8c8", width=2)
    out.save(HERE / "EXP3_grid.png")
    print("saved", out.size)


if __name__ == "__main__":
    main()
