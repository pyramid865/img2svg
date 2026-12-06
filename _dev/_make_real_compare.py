"""生成原图 / 竞品 v1.1.0 / 我们 v7.30 的三栏真实对比图。"""
from __future__ import annotations

import os
import cv2
import numpy as np
from PIL import Image, ImageDraw

D = "F:/DSH-Work/workspace/img2svg/_dev/_imtvec_real_run"
SRC = "C:/Users/ASUS/Desktop/转SVG/63058f55174b337fccdafd256e486278.png"
OUT = "F:/DSH-Work/workspace/交付/竞品学习-v1.1.0/对比-v1.1.0-真实跑图-原图_竞品_我们.png"


def load_white_bg(path, size=(1200, 1200)):
    im = Image.open(path).convert("RGBA")
    bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
    bg.alpha_composite(im)
    return bg.convert("RGB").resize(size, Image.Resampling.LANCZOS)


orig = load_white_bg(SRC)
imt = load_white_bg(os.path.join(D, "imtvec.png"))
ours = load_white_bg(os.path.join(D, "ours.png"))

for name, arr in (("原图", orig), ("竞品", imt), ("我们", ours)):
    a = np.asarray(arr)
    print(name, "PSNR vs 原图 =", round(float(cv2.PSNR(np.asarray(orig), a)), 2), "dB")

W = 400
H = 400
canvas = Image.new("RGB", (W * 3 + 40, H * 2 + 110), (245, 245, 245))
d = ImageDraw.Draw(canvas)
titles = ("原图（透明底已合白）", "竞品 v1.1.0（104 色）", "我们 v7.30（484 色）")
for i, (t, im) in enumerate(zip(titles, (orig, imt, ours))):
    x = i * (W + 20)
    d.text((x + 6, 12), t, fill=(20, 20, 20))
    canvas.paste(im.resize((W, H), Image.Resampling.LANCZOS), (x, 38))
    # 局部放大：脸部/身体中心
    box = (330, 400, 870, 940)
    crop = im.crop(box).resize((W, H), Image.Resampling.NEAREST)
    d.text((x + 6, H + 52), "中心局部放大", fill=(20, 20, 20))
    canvas.paste(crop, (x, H + 76))

os.makedirs(os.path.dirname(OUT), exist_ok=True)
canvas.save(OUT)
print("saved", OUT)
