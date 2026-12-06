# -*- coding: utf-8 -*-
"""限色版四列对比 v2：原图 / v9全色 / 限色128(预滤波) / 限色256(预滤波) / 嘻嘻宝。"""
import io
import resvg_py
from PIL import Image, ImageDraw

D = "F:/DSH-Work/workspace/img2svg/_dev/v8_truth/"
SRC = "C:/Users/ASUS/Desktop/转SVG/2880px-库洛游戏嘉年华-开幕.jpg"


def render(p):
    d = resvg_py.svg_to_bytes(svg_path=p, background="#ffffff")
    return Image.open(io.BytesIO(d)).convert("RGB")


def build(items, box, cell, out_name):
    W, H = cell
    out = Image.new("RGB", (W * len(items), H + 26), "white")
    dr = ImageDraw.Draw(out)
    face = Image.open(SRC).convert("RGB")
    for i, (name, p) in enumerate(items):
        if p is None:
            im, sx, sy = face, 1.0, 1.0
        else:
            im = render(p)
            sx, sy = im.width / 2880.0, im.height / 1620.0
        x0, y0, x1, y1 = box
        out.paste(im.crop((int(x0 * sx), int(y0 * sy), int(x1 * sx), int(y1 * sy)))
                  .resize((W, H), Image.LANCZOS), (i * W, 26))
        dr.text((i * W + 6, 6), name, fill="black")
    out.save(D + out_name)
    print("saved", out_name)


ITEMS = [
    ("原图", None),
    ("v9 全色", D + "lc_v9.svg"),
    ("限色128+去噪", D + "lc_q128f.svg"),
    ("限色256+去噪", D + "lc_q256f.svg"),
    ("嘻嘻宝", "F:/DSH-Work/workspace/img2svg/_dev/库洛嘉年华/ref.svg"),
]
build(ITEMS, (0, 0, 2880, 1620), (400, 225), "q2_full_5col.png")
build(ITEMS, (1500, 380, 1690, 570), (330, 354), "q2_face_5col.png")
