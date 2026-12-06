# -*- coding: utf-8 -*-
"""阶段 B 原型：按指定分色配置生成纯色块 SVG，不改主程序、不改默认引擎。

用法：
  python make_svg.py 原图 输出.svg --config '{"vote":1.0,"blur":1.0,"speck":16,"merge":0.02,"median":1}' --bands 56 --detail 18
"""
import argparse
import io
import json
import os
import sys
import tempfile
import time

sys.path.insert(0, r"F:/DSH-Work/workspace/img2svg")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cv2
import numpy as np
from PIL import Image

import core
import linefirst as lf
from ablate import posterize_cfg


def make_palette(labels, rgb, lab_w=None):
    """每档颜色取原图该档像素的截尾中位数（与 linefirst.posterize 一致）。
    注意必须用 sRGB 像素求中位数，不能用 OKLab 数值——那是 0~1 的颜色空间，
    直接转 uint8 会变成全黑（本次原型踩过的坑）。"""
    n = int(labels.max()) + 1
    flat_l, flat_s = labels.ravel(), rgb.reshape(-1, 3)
    order = np.argsort(flat_l, kind="stable")
    sl, ss = flat_l[order], flat_s[order]
    b = np.searchsorted(sl, np.arange(n + 1))
    pal = np.zeros((n, 3), np.uint8)
    for c in np.unique(labels):
        seg = ss[b[c]:b[c + 1]]
        if not len(seg):
            continue
        med = np.median(seg, 0)
        if len(seg) >= 64:
            d = np.abs(seg.astype(np.float32) - med).sum(1)
            keep = d <= np.percentile(d, 60)
            if keep.sum() >= 16:
                med = np.median(seg[keep], 0)
        pal[c] = med
    return pal


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--config", required=True, help="JSON 配置")
    ap.add_argument("--bands", type=int, default=56)
    ap.add_argument("--detail", type=int, default=18)
    ap.add_argument("--dewhite", type=int, default=0, help="1=跑白点清理（默认关，阶段B先看裸结果）")
    ap.add_argument("--smooth", type=int, default=0, help="1=跑边界顺滑（默认关）")
    args = ap.parse_args()
    cfg = json.loads(args.config)
    t0 = time.time()
    rgb = lf._load_rgb(args.src)
    oh, ow = rgb.shape[:2]
    ww = min(int(ow), int(lf.MAX_WORK_W))
    if ow > ww:
        work = cv2.resize(rgb, (ww, max(1, int(round(oh * ww / ow)))), interpolation=cv2.INTER_AREA)
    else:
        work = rgb
    h, w = work.shape[:2]
    lab_w = lf._oklab_w(work)
    labels = posterize_cfg(work, args.bands, args.detail,
                           cfg.get("vote", 3.0), cfg.get("blur", 4.0),
                           cfg.get("speck", 48), cfg.get("merge", 0.040),
                           cfg.get("median", 3), lf.EDGE_THR)
    pal = make_palette(labels, work, lab_w)
    fill = pal[labels]
    if args.dewhite:
        fill, _ = lf.strip_isolated_bright(fill)
    if args.smooth:
        fill, _, _ = lf.smooth_color_edges(fill)
    _, n_reg = lf._label_by_value(labels)
    print(f"分色完成：{n_reg} 个连通块，{int(labels.max())+1} 档，耗时 {time.time()-t0:.1f}s")

    tmp = tempfile.mkdtemp(prefix="v8stageb_")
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
    svg = core._set_root(svg, w, h, ow / float(w), "v8 stage B prototype")
    svg = svg.replace("<svg ", '<svg data-engine="v8-stage-b" ', 1)
    with io.open(args.dst, "w", encoding="utf-8") as f:
        f.write(svg)
    print(f"SVG 已写出：{args.dst}（总耗时 {time.time()-t0:.1f}s）")


if __name__ == "__main__":
    main()
