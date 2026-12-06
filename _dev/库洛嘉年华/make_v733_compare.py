# -*- coding: utf-8 -*-
"""生成 v7.33 自动选色数的正式对比图。"""
import os
from PIL import Image, ImageDraw, ImageFont
D = 'F:/DSH-Work/workspace/img2svg/_dev/库洛嘉年华/'
O = 'F:/DSH-Work/workspace/交付/v7.33.0-先定线填色线/'
os.makedirs(O, exist_ok=True)
try:
    F = ImageFont.truetype('C:/Windows/Fonts/msyh.ttc', 26)
    F2 = ImageFont.truetype('C:/Windows/Fonts/msyh.ttc', 24)
except Exception:
    F = F2 = ImageFont.load_default()

def load(p, w):
    im = Image.open(p).convert('RGB')
    return im.resize((w, int(round(im.height * w / float(im.width)))), Image.LANCZOS)

src = load(r'C:/Users/ASUS/Desktop/转SVG/2880px-库洛游戏嘉年华-开幕.jpg', 1200)
old = load(D + 'ours_full.png', 1200)      # v7.32 固定56档
new = load(D + 'v733.png', 1200)           # v7.33 自动144档
ref = load(D + 'ref_full.png', 1200)       # 嘻嘻宝
h = max(src.height, old.height, new.height, ref.height)

# ---- 全图 2x2 ----
W = 1200
canvas = Image.new('RGB', (W * 2, (h + 44) * 2), (255, 255, 255))
d = ImageDraw.Draw(canvas)
labels = [
    '① 原图',
    '② 旧版 v7.32（固定56档 / 74色）',
    '③ 新版 v7.33（自动144档 / 202色）',
    '④ 嘻嘻宝参考（144色）',
]
for i, (im, lab) in enumerate(zip((src, old, new, ref), labels)):
    x = (i % 2) * W
    y = (i // 2) * (h + 44)
    d.text((x + 10, y + 7), lab, fill=(0, 0, 0), font=F)
    canvas.paste(im, (x, y + 44))
p1 = O + '对比-库洛-原图_旧版_新版_嘻嘻宝.png'
canvas.save(p1)
print(p1, canvas.size)

# ---- 局部放大：同一区域三栏 ----
# 在 1440 宽渲染图上的中心人物区域
box = (430, 90, 790, 430)
def crop(im, b, zoom_w=760):
    sx = im.width / 1440.0
    sy = im.height / 810.0
    bb = (int(b[0]*sx), int(b[1]*sy), int(b[2]*sx), int(b[3]*sy))
    c = im.crop(bb)
    return c.resize((zoom_w, int(round(c.height*zoom_w/c.width))), Image.LANCZOS)
co, cn, cr = crop(old, box), crop(new, box), crop(ref, box)
zw = co.width
canvas2 = Image.new('RGB', (zw*3, co.height + 54), (255, 255, 255))
d2 = ImageDraw.Draw(canvas2)
for i, (im, lab) in enumerate(((co, '旧版 v7.32（56档）'), (cn, '新版 v7.33（144档）'), (cr, '嘻嘻宝'))):
    x = i*zw
    d2.text((x+8, 6), lab, fill=(0,0,0), font=F2)
    canvas2.paste(im, (x, 44))
p2 = O + '对比-库洛-局部放大-旧版_新版_嘻嘻宝.png'
canvas2.save(p2)
print(p2, canvas2.size)
