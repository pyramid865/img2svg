# -*- coding: utf-8 -*-
"""生成关键测试图缩略拼图，便于人工确认判据是否合理。"""
import os
from PIL import Image, ImageDraw, ImageFont
D = 'C:/Users/ASUS/Desktop/转SVG'
OUT = 'F:/DSH-Work/workspace/img2svg/_dev/库洛嘉年华/sheet.png'
names = [
    ('2880px-库洛游戏嘉年华-开幕.jpg', '库洛(纹理爆炸/需升档)'),
    ('3072.jpg', 'P5(漫画/保持56档)'),
    ('913770c68e22250617bd98ca0530736e.jpg', '913770 uniq高'),
    ('65de10ebbbbb688fed4fc7ccc422e246.jpg', '65de10 uniq高'),
    ('33df265cf8a7daa843879e3cce9ca09a.jpeg', '33df uniq中高'),
    ('63058f55174b337fccdafd256e486278.png', '63058 扁平插画'),
]
W, H = 440, 300
canvas = Image.new('RGB', (W * 3, (H + 30) * 2), (255, 255, 255))
d = ImageDraw.Draw(canvas)
try:
    font = ImageFont.truetype('C:/Windows/Fonts/msyh.ttc', 20)
except Exception:
    font = ImageFont.load_default()
for i, (name, label) in enumerate(names):
    im = Image.open(os.path.join(D, name)).convert('RGB')
    im.thumbnail((W, H), Image.LANCZOS)
    x = (i % 3) * W + (W - im.width) // 2
    y = (i // 3) * (H + 30) + 30
    canvas.paste(im, (x, y))
    d.text(((i % 3) * W + 6, (i // 3) * (H + 30) + 5), label, fill=(0, 0, 0), font=font)
canvas.save(OUT)
print(OUT, canvas.size)
