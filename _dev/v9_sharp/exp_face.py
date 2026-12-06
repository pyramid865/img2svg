# -*- coding: utf-8 -*-
"""探针：脸部小图扫 vtracer 参数，看五官细节是在哪一步被吃掉的。

背景：全色 43318 色的结果脸也已经糊，说明问题在「描摹」而不是「降色」。
候选元凶：
  layer_difference=12  相邻层色差小于 12 就合并 -> 明暗层次（鼻影/眼窝/脸颊渐变）被并掉
  filter_speckle=4     小于 4 像素的碎块直接丢 -> 睫毛/高光点被丢
  color_precision=6    每通道 64 档 -> 理论够用
用法：python exp_face.py
"""
import sys, io, time
from pathlib import Path
import vtracer
import resvg_py
from PIL import Image, ImageDraw, ImageFont

SRC = r"C:/Users/ASUS/Desktop/转SVG/2880px-库洛游戏嘉年华-开幕.jpg"
FACE = (1500, 355, 1800, 620)          # 脸+头发局部
OUT = Path(".")


def crop_face():
    im = Image.open(SRC).convert("RGB").crop(FACE)
    im.save("FACE_in.png")
    return im


CASES = [
    ("A 现状 ld12 sp4", dict(color_precision=6, filter_speckle=4, layer_difference=12,
                            corner_threshold=30, length_threshold=2.0, splice_threshold=30)),
    ("B ld4", dict(color_precision=6, filter_speckle=4, layer_difference=4,
                   corner_threshold=30, length_threshold=2.0, splice_threshold=30)),
    ("C ld2 sp2", dict(color_precision=6, filter_speckle=2, layer_difference=2,
                       corner_threshold=30, length_threshold=2.0, splice_threshold=30)),
    ("D ld4 sp1 c60", dict(color_precision=6, filter_speckle=1, layer_difference=4,
                           corner_threshold=60, length_threshold=2.0, splice_threshold=30)),
    ("E cp8 ld2 sp1", dict(color_precision=8, filter_speckle=1, layer_difference=2,
                           corner_threshold=30, length_threshold=2.0, splice_threshold=30)),
]


def render(path):
    d = resvg_py.svg_to_bytes(svg_path=path, background="#ffffff")
    return Image.open(io.BytesIO(d)).convert("RGB")


def main():
    src = crop_face()
    f = ImageFont.truetype("C:/Windows/Fonts/msyhbd.ttc", 20)
    cols = [("原图", src)]
    for name, kw in CASES:
        p = OUT / ("FACE_%s.svg" % name.split()[0])
        t0 = time.time()
        vtracer.convert_image_to_svg_py("FACE_in.png", str(p), colormode="color",
                                        mode="spline", path_precision=2, **kw)
        im = render(str(p))
        n = p.read_text(encoding="utf-8", errors="ignore").count("<path")
        print("%-18s 路径=%-6d %.1fs" % (name, n, time.time() - t0))
        cols.append(("%s·%dp" % (name, n), im))

    # 两行：脸 3.2 倍、眼 10 倍
    regions = [("脸 3.2倍", 40, 60, 190, 180, 32, 10), ("眼 10倍", 80, 95, 110, 55, 100, 10)]
    rows = []
    for t, x0, y0, w, h, num, den in regions:
        cells = []
        for n, im in cols:
            k = num / den
            sx, sy = im.width / (FACE[2] - FACE[0]), im.height / (FACE[3] - FACE[1])
            cells.append(im.crop((int(x0 * sx), int(y0 * sy), int((x0 + w) * sx),
                                  int((y0 + h) * sy))).resize((int(w * k), int(h * k)), Image.LANCZOS))
        rows.append((t, cells))
    cw = max(c[0].width for _, c in rows)
    ch = max(c[0].height for _, c in rows)
    out = Image.new("RGB", (cw * len(cols), (ch + 34) * len(rows)), "white")
    d = ImageDraw.Draw(out)
    for i, (n, _) in enumerate(cols):
        tw = d.textlength(n, font=f)
        d.text((i * cw + (cw - tw) / 2, 4), n, fill="#111", font=f)
    for r, (t, cells) in enumerate(rows):
        y = r * (ch + 34) + 34
        for i, c in enumerate(cells):
            out.paste(c, (i * cw, y))
        d.text((4, y + 4), t, fill="#fff", font=f)
    out.save("EXP_FACE.png")
    w, h = out.size
    s = min(1.0, 2500 / w)
    out.resize((int(w * s), int(h * s)), Image.LANCZOS).save("EXP_FACE_s.png")
    print(out.size)


if __name__ == "__main__":
    main()
