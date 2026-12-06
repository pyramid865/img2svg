# -*- coding: utf-8 -*-
"""探针2：改变 vtracer 的「分层方式」与「形状模式」，看能否保住瞳孔/高光/细睫毛。

已知：color_precision 6→8、layer_difference 12→2、filter_speckle 4→1 都救不回
瞳孔黑洞与高光点，最后都变成一块紫色团。说明被吃掉的原因不是「量化精度不够」，
而是分层结构本身把它们跟邻近色并成一层。

要试的：
  hierarchical: stacked（默认，逐层叠加）vs cutout（每层独立不叠加）
  mode: spline（曲线圆滑）vs polygon（直线段，理论上更锐利、不抹细节）vs pixel（像素级）
"""
import io, time
from pathlib import Path
import vtracer
import resvg_py
from PIL import Image, ImageDraw, ImageFont

FACE = "FACE_in.png"
CASES = [
    ("A1 stacked·spline·ld2", dict(hierarchical="stacked", mode="spline", layer_difference=2)),
    ("A2 cutout·spline·ld2", dict(hierarchical="cutout", mode="spline", layer_difference=2)),
    ("A3 stacked·polygon·ld2", dict(hierarchical="stacked", mode="polygon", layer_difference=2)),
    ("A4 cutout·polygon·ld2", dict(hierarchical="cutout", mode="polygon", layer_difference=2)),
    ("A5 stacked·polygon·ld8", dict(hierarchical="stacked", mode="polygon", layer_difference=8)),
    ("A6 cutout·polygon·ld8", dict(hierarchical="cutout", mode="polygon", layer_difference=8)),
    ("A7 stacked·spline·ld8", dict(hierarchical="stacked", mode="spline", layer_difference=8)),
]


def render(path):
    d = resvg_py.svg_to_bytes(svg_path=path, background="#ffffff")
    return Image.open(io.BytesIO(d)).convert("RGB")


def main():
    src = Image.open(FACE).convert("RGB")
    f = ImageFont.truetype("C:/Windows/Fonts/msyhbd.ttc", 24)
    cols = [("原图", src)]
    for name, kw in CASES:
        p = Path("P2_%s.svg" % name.split()[0])
        t0 = time.time()
        vtracer.convert_image_to_svg_py(FACE, str(p), colormode="color",
                                        filter_speckle=1, color_precision=8,
                                        corner_threshold=30, length_threshold=2.0,
                                        splice_threshold=30, path_precision=2, **kw)
        im = render(str(p))
        n = p.read_text(encoding="utf-8", errors="ignore").count("<path")
        print("%-24s 路径=%-6d %.1fs  %.1fKB" % (name, n, time.time() - t0, p.stat().st_size / 1024))
        cols.append(("%s·%d" % (name, n), im))

    # 眼睛区域（FACE_in 里眼睛大约 x 80-190, y 95-150）
    x0, y0, w, h, k = 78, 92, 118, 60, 9
    cells = [(n, im.crop((x0, y0, x0 + w, y0 + h)).resize((w * k, h * k), Image.LANCZOS))
             for n, im in cols]
    cw = cells[0][1].width
    ch = cells[0][1].height
    out = Image.new("RGB", (cw * 4, (ch + 34) * 2), "white")
    d = ImageDraw.Draw(out)
    for i, (n, im) in enumerate(cells):
        r, c = divmod(i, 4)
        x, y = c * cw, r * (ch + 34)
        out.paste(im, (x, y + 34))
        d.text((x + 8, y + 4), n, fill="#111", font=f)
    out.save("EXP_FACE2.png")
    print(out.size)


if __name__ == "__main__":
    main()
