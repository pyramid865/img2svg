# -*- coding: utf-8 -*-
"""阶段 C 正式原型：干净色板 → 几何化长圆弧色块 → 彩色细笔画。

不再走 vtracer 的短贝塞尔（实测 54,802 段一段都拟不成圆弧），
改用项目已有的 geom_trace 基元拟合器直接从色块图描轮廓（L / A / Q / C）。

参数说明：
  --tol（2.8）：折线拟合误差容忍（px）。调大→更多段变成圆弧、边缘更顺但可能偏离原边缘；调小→更贴原图、圆弧少。
  --smooth（2.6）：轮廓平滑强度（px）。调大→毛刺少但细角被磨圆；调小→细节保留但可能有锯齿。
  --corner（60）：角点判定角度（度）。调大→更少角点、更长圆弧；调小→切得更碎、更贴原形状。
  --min-area（170）：小于这个面积的色块直接丢掉。调大→画面干净但丢小装饰；调小→细节多但可能有量化碎点。
  --line-width（1.5）：笔画粗细（px）。调大→线更醒目但可能糊住细节；调小→更细但可能看不清。
  --high（0.12）：线检测门槛。调大→只留明显的线；调小→细线多但可能有噪点。
"""
import argparse
import io
import os
import sys
import time

sys.path.insert(0, r"F:/DSH-Work/workspace/img2svg")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, r"F:/DSH-Work/workspace/img2svg/_dev/v8_stage_b")

import cv2
import numpy as np
from scipy import ndimage as ndi

import geom_trace as gt
import linefirst as lf
import linenet_line as ln
from ablate import posterize_cfg
from make_svg import make_palette
from stage_c import boundary_mask


def geo_paths(labels, pal, tol, corner_deg, smooth, min_area,
              iso_scale, iso_sigma, contour_min_area, dilate, seam, min_len=6.0):
    h, w = labels.shape
    counts = np.bincount(labels.ravel(), minlength=len(pal))
    order = [int(i) for i in np.argsort(-counts) if counts[i] > 0]
    boxes = ndi.find_objects(labels.astype(np.int32) + 1)
    parts, npath, n_arc = [], 0, 0
    for c in order:
        if counts[c] < max(4, min_area // 3):
            continue
        sl = boxes[c] if c < len(boxes) else None
        if sl is None:
            continue
        y0, y1 = max(0, sl[0].start - 3), min(h, sl[0].stop + 3)
        x0, x1 = max(0, sl[1].start - 3), min(w, sl[1].stop + 3)
        if y1 - y0 < 3 or x1 - x0 < 3:
            continue
        crop = (labels[y0:y1, x0:x1] == c).astype(np.float32)
        if dilate > 0:
            crop = ndi.binary_dilation(crop, iterations=dilate).astype(np.float32)
        try:
            contours = gt._iso_contours(crop, scale=iso_scale, sigma=iso_sigma,
                                        offset=(x0, y0))
        except Exception:
            continue
        subs = []
        for xy in contours:
            d = gt._fit_closed(xy, tol, corner_deg, smooth,
                               min_area=contour_min_area, min_len=min_len)
            if d:
                subs.append(d)
                n_arc += d.count(" A ")
        if not subs:
            continue
        col = "#%02x%02x%02x" % tuple(int(v) for v in pal[c])
        # 每条子轮廓单独输出一个 path：嘻嘻宝是「一块色块一条 path」，
        # 合并成同色一整条会让评测口径和后续分色/打印都失真。
        for sub in subs:
            d = sub + (" " + sub if seam > 0 else "")
            parts.append('<path d="%s" fill="%s" fill-rule="nonzero"/>' % (d, col))
            npath += 1
    return "\n".join(parts), npath, n_arc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--bands", type=int, default=56)
    ap.add_argument("--detail", type=int, default=18)
    ap.add_argument("--tol", type=float, default=2.8)
    ap.add_argument("--smooth", type=float, default=2.6)
    ap.add_argument("--corner", type=float, default=60.0)
    ap.add_argument("--min-area", type=int, default=170)
    ap.add_argument("--contour-area", type=float, default=18.0)
    ap.add_argument("--min-len", type=float, default=6.0,
                    help="轮廓最小周长；调小保留更多细节碎块，调大画面更干净")
    ap.add_argument("--iso-scale", type=int, default=2)
    ap.add_argument("--iso-sigma", type=float, default=1.5)
    ap.add_argument("--dilate", type=int, default=1)
    ap.add_argument("--seam", type=float, default=0.0)
    ap.add_argument("--line-width", type=float, default=1.5)
    ap.add_argument("--high", type=float, default=0.12)
    ap.add_argument("--boundary", type=int, default=1)
    ap.add_argument("--no-line", action="store_true")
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
    h, w = work.shape[:2]
    lab_w = lf._oklab_w(work)
    labels = posterize_cfg(work, args.bands, args.detail,
                           3.0, 0.0, 48, 0.040, 3, lf.EDGE_THR)
    pal = make_palette(labels, work, lab_w)
    print(f"[1/3] 分色：{int(labels.max())+1} 档，{time.time()-t0:.1f}s", flush=True)

    paths, npath, n_arc = geo_paths(
        labels, pal, args.tol, args.corner, args.smooth, args.min_area,
        args.iso_scale, args.iso_sigma, args.contour_area, args.dilate, args.seam,
        args.min_len)
    print(f"[2/3] 几何化：{npath} 个色块，{n_arc} 条圆弧，{time.time()-t0:.1f}s", flush=True)

    svg = ('<?xml version="1.0" encoding="UTF-8"?>\n'
           '<svg data-engine="v8-stage-c-geo" xmlns="http://www.w3.org/2000/svg" '
           'version="1.1" width="%d" height="%d" viewBox="0 0 %d %d">\n'
           '<title>v8 stage C geometry + strokes</title>\n%s\n'
           % (ow, oh, w, h, paths))

    if not args.no_line:
        mask = ln.line_mask(work, high=args.high)
        bd = boundary_mask(pal[labels]) if args.boundary else None
        seg, nlines, ngroup = lf.colored_line_svg(
            work, mask, stroke_width=args.line_width,
            n_groups=48, min_len=8.0, eps=0.7, boundary=bd)
        print(f"[3/3] 笔画层：{nlines} 条线，{ngroup} 组颜色，{time.time()-t0:.1f}s", flush=True)
        if seg:
            svg += seg
    svg += "</svg>\n"
    with io.open(args.dst, "w", encoding="utf-8") as f:
        f.write(svg)
    print(f"输出：{args.dst}（总耗时 {time.time()-t0:.1f}s）", flush=True)


if __name__ == "__main__":
    main()
