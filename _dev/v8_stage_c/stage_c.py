# -*- coding: utf-8 -*-
"""阶段 C 原型：干净色板 + 彩色细笔画 + 长圆弧边缘。

不动主程序、不改默认引擎。流程：
  1) 关开阔区模糊的分色（阶段 B 结论）→ 纯色块底图
  2) vtracer 描摹 → 基础色块 SVG
  3) 贝塞尔段合并拟合成圆弧（arcify）
  4) 用线稿模型提细线，按原图颜色画彩色笔画层
  5) 两层合并输出

参数说明：
  --tol（0.8）：圆弧拟合误差容忍（px）。调大→更多短曲线变圆弧、边缘更顺但可能偏；调小→更贴原图、圆弧少。
  --line-width（1.5）：笔画粗细（px）。调大→线更粗更醒目但容易糊住细节；调小→更细更利落但可能看不清。定 1.5 是因为原图线条本身细，嘻嘻宝是 2.0 但它的线更多。
  --high（0.12）：线检测门槛。调大→只留最明显的线、干净但丢细发丝；调小→细线多但可能有噪点。沿用项目默认 0.12。
  --boundary（1）：是否只保留落在色块边界上的线。1→干净、不画材质纹理；0→线更多但可能脏。
"""
import argparse
import io
import os
import sys
import tempfile
import time

sys.path.insert(0, r"F:/DSH-Work/workspace/img2svg")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, r"F:/DSH-Work/workspace/img2svg/_dev/v8_stage_b")

import cv2
import numpy as np
from PIL import Image

import core
import linefirst as lf
import linenet_line as ln
from ablate import posterize_cfg
from make_svg import make_palette
from arcify import arcify_svg


def boundary_mask(fill):
    k = np.ones((3, 3), np.uint8)
    dil = cv2.dilate(fill, k)
    ero = cv2.erode(fill, k)
    b = (np.abs(dil.astype(np.int16) - ero.astype(np.int16)).sum(2) > 0)
    return cv2.dilate(b.astype(np.uint8), k).astype(bool)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--bands", type=int, default=56)
    ap.add_argument("--detail", type=int, default=18)
    ap.add_argument("--tol", type=float, default=0.8)
    ap.add_argument("--line-width", type=float, default=1.5)
    ap.add_argument("--high", type=float, default=0.12)
    ap.add_argument("--boundary", type=int, default=1)
    ap.add_argument("--no-arc", action="store_true")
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
    fill = pal[labels]
    _, n_reg = lf._label_by_value(labels)
    print(f"[1/4] 分色：{n_reg} 块，{int(labels.max())+1} 档，{time.time()-t0:.1f}s", flush=True)

    tmp = tempfile.mkdtemp(prefix="v8stagec_")
    png, raw = os.path.join(tmp, "fill.png"), os.path.join(tmp, "fill.svg")
    try:
        Image.fromarray(fill).save(png, "PNG", compress_level=1)
        core._vtrace(png, raw, **core._ref_kwargs(core.Settings(mode=core.MODE_REF)))
        svg = io.open(raw, encoding="utf-8").read()
    finally:
        for p in (png, raw):
            try:
                if os.path.isfile(p):
                    os.remove(p)
            except OSError:
                pass
        try:
            os.rmdir(tmp)
        except OSError:
            pass
    svg, _ = lf._snap_palette(svg, pal)
    svg = core._set_root(svg, w, h, ow / float(w), "v8 stage C prototype")
    print(f"[2/4] 描摹完成，{time.time()-t0:.1f}s", flush=True)

    if not args.no_arc:
        svg, na, ns, npth = arcify_svg(svg, args.tol)
        print(f"[3/4] 圆弧化：{ns} 段贝塞尔 → {na} 条圆弧（{npth} 条 path 改动），{time.time()-t0:.1f}s", flush=True)
    else:
        print("[3/4] 跳过圆弧化", flush=True)

    if not args.no_line:
        mask = ln.line_mask(work, high=args.high)
        bd = boundary_mask(fill) if args.boundary else None
        seg, npath, ngroup = lf.colored_line_svg(
            work, mask, stroke_width=args.line_width,
            n_groups=48, min_len=8.0, eps=0.7, boundary=bd)
        print(f"[4/4] 笔画层：{npath} 条线，{ngroup} 组颜色，{time.time()-t0:.1f}s", flush=True)
        if seg:
            svg = svg.replace("</svg>", seg + "</svg>")
    else:
        print("[4/4] 跳过笔画层", flush=True)

    svg = svg.replace("<svg ", '<svg data-engine="v8-stage-c" ', 1)
    with io.open(args.dst, "w", encoding="utf-8") as f:
        f.write(svg)
    print(f"输出：{args.dst}（总耗时 {time.time()-t0:.1f}s）", flush=True)


if __name__ == "__main__":
    main()
