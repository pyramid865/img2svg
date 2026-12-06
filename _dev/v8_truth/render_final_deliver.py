# -*- coding: utf-8 -*-
"""最终交付对比：原图 / 旧v8(糊) / 新v9降色160 / 嘻嘻宝。整图+脸部。

注意：标题必须用中文字体（微软雅黑），PIL 默认字体画不出中文会变成方块。
"""
import io
import resvg_py
from PIL import Image, ImageDraw, ImageFont

D = "F:/DSH-Work/workspace/img2svg/_dev/v8_truth/"
LC = "C:/Users/ASUS/Desktop/转SVG/2880px-库洛游戏嘉年华-开幕.jpg"
P5 = "C:/Users/ASUS/Desktop/转SVG/3072.jpg"
XIXI_LC = "F:/DSH-Work/workspace/img2svg/_dev/库洛嘉年华/ref.svg"
XIXI_P5 = "F:/DSH-Work/workspace/img2svg/_dev/库洛嘉年华/p5-ref.svg"

FONT_PATH = "C:/Windows/Fonts/msyhbd.ttc"   # 微软雅黑粗体，标题清楚
HEAD_H = 42                                  # 顶部标题栏高度
FONT_SIZE = 24


def font(size=FONT_SIZE):
    try:
        return ImageFont.truetype(FONT_PATH, size)
    except Exception:
        return ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", size)


def R(p):
    d = resvg_py.svg_to_bytes(svg_path=p, background="#ffffff")
    return Image.open(io.BytesIO(d)).convert("RGB")


def build(items, src_path, box, cell, out_name):
    W, H = cell
    out = Image.new("RGB", (W * len(items), H + HEAD_H), "white")
    dr = ImageDraw.Draw(out)
    f = font()
    src = Image.open(src_path).convert("RGB")
    for i, (name, p) in enumerate(items):
        if p is None:
            im, sx, sy = src, 1.0, 1.0
        else:
            im = R(p)
            sx, sy = im.width / float(src.width), im.height / float(src.height)
        x0, y0, x1, y1 = box
        tile = im.crop((int(x0 * sx), int(y0 * sy), int(x1 * sx), int(y1 * sy)))
        tile = tile.resize((W, H), Image.LANCZOS)
        out.paste(tile, (i * W, HEAD_H))

        # 标题：居中画在自己那格顶部，超宽自动缩字号
        fs = FONT_SIZE
        tw = dr.textlength(name, font=f)
        while tw > W - 16 and fs > 12:
            fs -= 2
            f = font(fs)
            tw = dr.textlength(name, font=f)
        dr.text((i * W + (W - tw) / 2, HEAD_H - fs - 6), name, fill="#1a1a1a", font=f)
        f = font()

        # 分格竖线，方便看出每格边界
        if i:
            dr.line([(i * W, 0), (i * W, H + HEAD_H)], fill="#d0d0d0", width=2)
    dr.line([(0, HEAD_H), (W * len(items), HEAD_H)], fill="#d0d0d0", width=2)
    out.save(D + out_name)
    print("saved", out_name)


# ===== 库洛 =====
lc_items = [
    ("原图", None),
    ("旧 v8（糊）", D + "../v8_stage_d/lc_v8engine.svg"),
    ("新 v9 降色 160 色", D + "lc_final160.svg"),
    ("嘻嘻宝（对标）", XIXI_LC),
]
build(lc_items, LC, (0, 0, 2880, 1620), (400, 225), "FINAL_lc_full.png")
build(lc_items, LC, (1500, 380, 1690, 570), (330, 354), "FINAL_lc_face.png")

# ===== P5 =====
p5_items = [
    ("原图", None),
    ("旧 v8（糊）", D + "../v8_stage_d/p5_v8engine.svg"),
    ("新 v9 降色 160 色", D + "p5_final160.svg"),
    ("嘻嘻宝（对标）", XIXI_P5),
]
build(p5_items, P5, (0, 0, 3072, 2048), (400, 267), "FINAL_p5_full.png")
build(p5_items, P5, (300, 200, 700, 600), (330, 330), "FINAL_p5_face.png")
