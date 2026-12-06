# -*- coding: utf-8 -*-
"""v9.1 交付出图：原图 / v9现状 / v9+边界平滑 / 嘻嘻宝，局部放大四列。
标题统一用微软雅黑，避免方块乱码。
"""
import io
import shutil
from pathlib import Path

import resvg_py
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
V8 = Path(r"F:/DSH-Work/workspace/img2svg/_dev/v8_truth")
OUT = Path(r"F:/DSH-Work/workspace/交付/v8.0.0-核心引擎重写")
LC = r"C:/Users/ASUS/Desktop/转SVG/2880px-库洛游戏嘉年华-开幕.jpg"
P5 = r"C:/Users/ASUS/Desktop/转SVG/3072.jpg"
XIXI_LC = r"F:/DSH-Work/workspace/img2svg/_dev/库洛嘉年华/ref.svg"
XIXI_P5 = r"F:/DSH-Work/workspace/img2svg/_dev/库洛嘉年华/p5-ref.svg"

FONT_PATH = "C:/Windows/Fonts/msyhbd.ttc"
HEAD = 40


def R(p):
    d = resvg_py.svg_to_bytes(svg_path=str(p), background="#ffffff")
    return Image.open(io.BytesIO(d)).convert("RGB")


def build(items, src_path, box, cell, out_path, fs=22):
    W, H = cell
    out = Image.new("RGB", (W * len(items), H + HEAD), "white")
    dr = ImageDraw.Draw(out)
    src = Image.open(src_path).convert("RGB")
    font = ImageFont.truetype(FONT_PATH, fs)
    for i, (name, p) in enumerate(items):
        im = src if p is None else R(p)
        sx, sy = im.width / float(src.width), im.height / float(src.height)
        x0, y0, x1, y1 = box
        out.paste(im.crop((int(x0 * sx), int(y0 * sy), int(x1 * sx), int(y1 * sy)))
                  .resize((W, H), Image.LANCZOS), (i * W, HEAD))
        tw = dr.textlength(name, font=font)
        dr.text((i * W + (W - tw) / 2, HEAD - fs - 8), name, fill="#1a1a1a", font=font)
        if i:
            dr.line([(i * W, 0), (i * W, H + HEAD)], fill="#d0d0d0", width=2)
    dr.line([(0, HEAD), (W * len(items), HEAD)], fill="#d0d0d0", width=2)
    out.save(str(out_path))
    print("saved", out_path, out.size)


# ---- 库洛 ----
lc_items = [
    ("原图", None),
    ("v9 现状（有台阶）", V8 / "lc_final160.svg"),
    ("v9.1 边界平滑", HERE / "S2.svg"),
    ("嘻嘻宝（对标）", XIXI_LC),
]
build(lc_items, LC, (1500, 380, 1690, 570), (340, 340),
      OUT / "v9.1平滑-库洛-脸部对比-v8.0.0.png", fs=20)
build(lc_items, LC, (1600, 280, 1740, 400), (400, 343),
      OUT / "v9.1平滑-库洛-边缘对比-v8.0.0.png", fs=20)

# ---- P5 ----
p5_items = [
    ("原图", None),
    ("v9 现状（有台阶）", V8 / "p5_final160.svg"),
    ("v9.1 边界平滑", HERE / "S_p5.svg"),
    ("嘻嘻宝（对标）", XIXI_P5),
]
build(p5_items, P5, (300, 200, 700, 600), (340, 340),
      OUT / "v9.1平滑-P5-局部对比-v8.0.0.png", fs=20)

# ---- SVG 资产 ----
shutil.copyfile(str(HERE / "S2.svg"), str(OUT / "v9.1平滑-库洛-160色-v8.0.0.svg"))
shutil.copyfile(str(HERE / "S_p5.svg"), str(OUT / "v9.1平滑-P5-160色-v8.0.0.svg"))
print("svg copied")
