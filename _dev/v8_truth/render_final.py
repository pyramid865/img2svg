# -*- coding: utf-8 -*-
"""渲染最终四列对比：原图 / v8旧方案 / v9新方案 / 嘻嘻宝。整图 + 脸部特写。"""
import io
import resvg_py

from PIL import Image, ImageDraw, ImageFont
_CN_FONT = ImageFont.truetype("C:/Windows/Fonts/msyhbd.ttc", 18)

D = "F:/DSH-Work/workspace/img2svg/_dev/v8_truth/"
SRC_LC = "C:/Users/ASUS/Desktop/转SVG/2880px-库洛游戏嘉年华-开幕.jpg"

ITEMS = [
    ("原图", None, None),
    ("我们 v8 (旧)", D + "../v8_stage_d/lc_v8engine.svg", None),
    ("我们 v9 (新·直接描摹)", D + "lc_v9.svg", None),
    ("嘻嘻宝", "F:/DSH-Work/workspace/img2svg/_dev/库洛嘉年华/ref.svg", None),
]


def render(svg_path, size=None):
    d = resvg_py.svg_to_bytes(svg_path=svg_path, background="#ffffff")
    im = Image.open(io.BytesIO(d)).convert("RGB")
    return im


def build(box, cell, out_name):
    W, H = cell
    out = Image.new("RGB", (W * len(ITEMS), H + 26), "white")
    dr = ImageDraw.Draw(out)
    face = Image.open(SRC_LC).convert("RGB")
    for i, (name, p, _) in enumerate(ITEMS):
        if p is None:
            im = face
            sx, sy = 1.0, 1.0
        else:
            im = render(p)
            sx, sy = im.width / 2880.0, im.height / 1620.0
        x0, y0, x1, y1 = box
        crop = im.crop((int(x0 * sx), int(y0 * sy), int(x1 * sx), int(y1 * sy)))
        out.paste(crop.resize((W, H), Image.LANCZOS), (i * W, 26))
        dr.text((i * W + 8, 4), name, fill="#1a1a1a", font=_CN_FONT)
    out.save(D + out_name)
    print("saved", out_name, out.size)


# 整图
build((0, 0, 2880, 1620), (520, 293), "final_full_4col.png")
# 脸部特写
build((1500, 380, 1690, 570), (400, 428), "final_face_4col.png")
