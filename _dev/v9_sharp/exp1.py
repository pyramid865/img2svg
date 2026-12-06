# -*- coding: utf-8 -*-
"""实验1：碎点阈值 / 坐标精度 / 描摹前保边去噪，对「碎块+毛边+白针孔」的影响。

对照列：A 现状 / B 碎点12 / C 碎点12+精度3 / D 保边去噪+碎点12+精度3 / 嘻嘻宝
行：眼睛、发丝边界、黑带白饰（同一区域 4 倍放大）
"""
import io
import os
import re
import sys
import time
from pathlib import Path

import cv2
import numpy as np
import resvg_py
import vtracer
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent           # img2svg/
sys.path.insert(0, str(ROOT))
import svg_reduce                     # noqa: E402

SRC = r"C:/Users/ASUS/Desktop/转SVG/2880px-库洛游戏嘉年华-开幕.jpg"
XIXI = r"F:/DSH-Work/workspace/img2svg/_dev/库洛嘉年华/ref.svg"
COLORS = 160
SRC_W, SRC_H = 2880.0, 1620.0

VARIANTS = [
    ("A 现状（碎点4·精度2）", dict(speckle=4, prec=2, filt=None)),
    ("B 碎点12", dict(speckle=12, prec=2, filt=None)),
    ("C 碎点12·精度3", dict(speckle=12, prec=3, filt=None)),
    ("D 保边去噪+碎点12·精度3", dict(speckle=12, prec=3, filt="bilateral")),
]

REGIONS = [
    ("眼睛/镜框", 1670, 520, 130, 110),
    ("发丝与背景边界", 1610, 300, 130, 110),
    ("黑带白饰（小面积）", 1470, 740, 130, 110),
]

FONT = ImageFont.truetype("C:/Windows/Fonts/msyhbd.ttc", 20)


def prefilter(path, out):
    # OpenCV 在 Windows 上读不了中文路径，先当二进制读进来再解码
    buf = np.fromfile(path, dtype=np.uint8)
    im = cv2.imdecode(buf, cv2.IMREAD_COLOR)
    if im is None:
        raise RuntimeError("读图失败：%s" % path)
    # 保边去噪：只抹平渐变噪点，不跨边界糊色（d=9 邻域, sigmaColor 越大越敢跨色）
    out_im = cv2.bilateralFilter(im, d=9, sigmaColor=24, sigmaSpace=9)
    ok, enc = cv2.imencode(".png", out_im)
    enc.tofile(out)
    return out


def run(tag, cfg):
    src = SRC
    if cfg["filt"] == "bilateral":
        src = prefilter(SRC, str(HERE / "src_bilateral.png"))
    svg = HERE / ("%s_raw.svg" % tag)
    t0 = time.time()
    vtracer.convert_image_to_svg_py(
        str(src), str(svg), colormode="color", mode="spline",
        filter_speckle=cfg["speckle"], color_precision=6, layer_difference=12,
        corner_threshold=30, length_threshold=2.0, splice_threshold=30,
        path_precision=cfg["prec"])
    r = svg_reduce.reduce_svg(str(svg), str(svg), COLORS, 0.2)
    txt = svg.read_text(encoding="utf-8", errors="ignore")
    sizes = []
    for d in re.findall(r'<path[^>]*?\bd="([^"]+)"', txt):
        nums = re.findall(r"-?\d+\.?\d*", d)
        if len(nums) >= 4:
            xs = [float(v) for v in nums[0::2]]
            ys = [float(v) for v in nums[1::2]]
            sizes.append((max(xs) - min(xs)) * (max(ys) - min(ys)))
    small = sum(1 for a in sizes if a < 400)      # 相当于原图 20×20 像素以下的小块
    print("%s: %d色 %d路径 小块%d 体积%.1fMB %.0fs"
          % (tag, r["new_colors"], txt.count("<path"), small,
             os.path.getsize(svg) / 1048576.0, time.time() - t0))
    return svg


def R(p):
    d = resvg_py.svg_to_bytes(svg_path=str(p), background="#ffffff")
    return Image.open(io.BytesIO(d)).convert("RGB")


def main():
    outs = []
    for i, (name, cfg) in enumerate(VARIANTS):
        outs.append((name, run("v%d" % i, cfg)))
    xixi = R(XIXI)
    cache = [(n, R(p)) for n, p in outs] + [("嘻嘻宝", xixi)]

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
    out.save(HERE / "EXP1_grid.png")
    print("saved", out.size)


if __name__ == "__main__":
    main()
