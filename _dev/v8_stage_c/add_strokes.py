# -*- coding: utf-8 -*-
"""把彩色细笔画层叠到已有 SVG 上（不改色块）。"""
import argparse
import io
import os
import sys
import time

sys.path.insert(0, r"F:/DSH-Work/workspace/img2svg")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, r"F:/DSH-Work/workspace/img2svg/_dev/v8_stage_b")

import cv2
import linefirst as lf
import linenet_line as ln
from ablate import posterize_cfg
from make_svg import make_palette
from stage_c import boundary_mask


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("svg")
    ap.add_argument("dst")
    ap.add_argument("--bands", type=int, default=56)
    ap.add_argument("--detail", type=int, default=18)
    ap.add_argument("--line-width", type=float, default=1.2)
    ap.add_argument("--high", type=float, default=0.16)
    ap.add_argument("--boundary", type=int, default=1)
    ap.add_argument("--min-len", type=float, default=10.0)
    args = ap.parse_args()
    t0 = time.time()
    rgb = lf._load_rgb(args.src)
    oh, ow = rgb.shape[:2]
    ww = min(int(ow), int(lf.MAX_WORK_W))
    if ow > ww:
        work = cv2.resize(rgb, (ww, max(1, int(round(oh * ww / ow)))),
                          interpolation=cv2.INTER_AREA)
    else:
        work = rgb
    lab_w = lf._oklab_w(work)
    labels = posterize_cfg(work, args.bands, args.detail,
                           3.0, 0.0, 48, 0.040, 3, lf.EDGE_THR)
    pal = make_palette(labels, work, lab_w)
    fill = pal[labels]
    mask = ln.line_mask(work, high=args.high)
    bd = boundary_mask(fill) if args.boundary else None
    seg, nlines, ngroup = lf.colored_line_svg(
        work, mask, stroke_width=args.line_width,
        n_groups=48, min_len=args.min_len, eps=0.7, boundary=bd)
    print(f"笔画：{nlines} 条线 / {ngroup} 组颜色，{time.time()-t0:.1f}s", flush=True)
    text = io.open(args.svg, encoding="utf-8").read()
    text = text.replace("</svg>", seg + "</svg>")
    io.open(args.dst, "w", encoding="utf-8").write(text)
    print(f"输出：{args.dst}", flush=True)


if __name__ == "__main__":
    main()
