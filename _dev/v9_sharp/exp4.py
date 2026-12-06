# -*- coding: utf-8 -*-
"""实验4：超采样描摹 —— 把限色图放大 2 倍再描，然后把坐标缩回原尺寸。
理由：1 倍描出的边界是像素台阶，圆弧拟合只能在小范围抹平；放大后台阶变成 2 像素级，
缩回去时就变成亚像素级的圆顺边界。
"""
import io
import os
import re
import sys
from pathlib import Path

import cv2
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
FONT = ImageFont.truetype("C:/Windows/Fonts/msyhbd.ttc", 20)

REGIONS = [
    ("眼睛/镜框", 1670, 520, 130, 110),
    ("发丝与背景边界", 1610, 300, 130, 110),
    ("黑带白饰（小面积）", 1470, 740, 130, 110),
]


def R(p):
    d = resvg_py.svg_to_bytes(svg_path=str(p), background="#ffffff")
    return Image.open(io.BytesIO(d)).convert("RGB")


def trace_scaled(q_bgr, dst, scale=2, speckle=8, corner=30, length=2.0, palette=None):
    """把限色图放大 scale 倍描摹，再把整张图缩回原始尺寸（viewBox 不变，套一层缩放）。"""
    big = cv2.resize(q_bgr, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)
    tmp = str(dst) + ".q.png"
    cv2.imencode(".png", big)[1].tofile(tmp)
    vtracer.convert_image_to_svg_py(
        tmp, str(dst), colormode="color", mode="spline",
        filter_speckle=speckle * scale, color_precision=8, layer_difference=2,
        corner_threshold=corner, length_threshold=length * scale,
        splice_threshold=30 * scale, path_precision=2)
    os.remove(tmp)
    if palette is not None:
        quant_svg.snap_colors(str(dst), palette)
    # 套缩放：把整幅内容缩回 1/scale，画布尺寸写回原始像素
    txt = Path(dst).read_text(encoding="utf-8", errors="ignore")
    m = re.search(r"<svg[^>]*>", txt)
    tag = m.group(0)
    new_tag = re.sub(r'width="[^"]*"', 'width="%d"' % int(SRC_W), tag, count=1)
    new_tag = re.sub(r'height="[^"]*"', 'height="%d"' % int(SRC_H), new_tag, count=1)
    head_end = m.end()
    body = txt[head_end:]
    tail = body.rfind("</svg>")
    inner = body[:tail]
    inner = '<g transform="scale(%f)">' % (1.0 / scale) + inner + "</g>"
    out = txt[:m.start()] + new_tag + inner + body[tail:]
    Path(dst).write_text(out, encoding="utf-8", newline="\n")


def main():
    bgr = quant_svg._read_bgr(SRC)
    q, n, pal = quant_svg.quantize(bgr, 160, 0.5, return_palette=True,
                                   prefilter=9, chroma_boost=0.2)
    print("量化色数", n)
    s2 = HERE / "G1.svg"
    trace_scaled(q, s2, 2, 8, 30, 2.0, pal)
    s3 = HERE / "G2.svg"
    trace_scaled(q, s3, 3, 8, 30, 2.0, pal)

    outs = [("E2 基线（1倍）", HERE / "base160.svg"),
            ("G1 超采样2倍", s2), ("G2 超采样3倍", s3), ("嘻嘻宝", XIXI)]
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
    LEFT, HH = 200, 46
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
    out.save(HERE / "EXP4_grid.png")
    print("saved", out.size)


if __name__ == "__main__":
    main()
