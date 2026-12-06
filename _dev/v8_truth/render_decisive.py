# -*- coding: utf-8 -*-
"""补一张“决定性证据”三方对比（原图 / 我们 v8 旧 / 我们 v9 新），标题用中文字体。"""
import io
import resvg_py
from PIL import Image, ImageDraw, ImageFont

D = "F:/DSH-Work/workspace/img2svg/_dev/v8_truth/"
LC = "C:/Users/ASUS/Desktop/转SVG/2880px-库洛游戏嘉年华-开幕.jpg"
FONT = ImageFont.truetype("C:/Windows/Fonts/msyhbd.ttc", 22)

def R(p):
    d = resvg_py.svg_to_bytes(svg_path=p, background="#ffffff")
    return Image.open(io.BytesIO(d)).convert("RGB")

items = [("原图", None), ("我们 v8（旧·糊）", D + "../v8_stage_d/lc_v8engine.svg"),
         ("我们 v9（新·直接描摹）", D + "lc_v9.svg")]
src = Image.open(LC).convert("RGB")
box = (1500, 380, 1690, 570)
W, H, HH = 340, 360, 40
out = Image.new("RGB", (W * len(items), H + HH), "white")
dr = ImageDraw.Draw(out)
for i, (name, p) in enumerate(items):
    im = src if p is None else R(p)
    sx, sy = im.width / src.width, im.height / src.height
    x0, y0, x1, y1 = box
    out.paste(im.crop((int(x0*sx), int(y0*sy), int(x1*sx), int(y1*sy))).resize((W, H), Image.LANCZOS),
              (i * W, HH))
    tw = dr.textlength(name, font=FONT)
    dr.text((i * W + (W - tw) / 2, HH - 28), name, fill="#1a1a1a", font=FONT)
    if i:
        dr.line([(i * W, 0), (i * W, H + HH)], fill="#d0d0d0", width=2)
dr.line([(0, HH), (W * len(items), HH)], fill="#d0d0d0", width=2)
out.save(D + "DECISIVE_3col.png")
print("saved", out.size)
