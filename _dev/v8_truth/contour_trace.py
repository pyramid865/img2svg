# -*- coding: utf-8 -*-
"""逐色轮廓矢量化：按色板逐色描轮廓，颜色原样保留（不经 vtracer 重新调色）。

为什么不用 vtracer 的颜色模式：实测它会在描摹时重新量化颜色，把淡粉肤色吃成白色。
本模块对每个色板色单独做二值掩膜 → 找轮廓 → 简化 → 填该色，颜色一个都不改。

CLI: python contour_trace.py 输入图 输出.svg --colors 128 [...]
"""
import argparse
import os
import time

import numpy as np
import cv2


def _read_bgr(path):
    return cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)


def _fmt(v):
    return ("%.2f" % v).rstrip("0").rstrip(".")


def mask_to_paths(mask, min_area=6.0, eps=0.8, min_pts=3):
    """二值掩膜 -> 外轮廓列表（不挖洞）。

    不挖洞是刻意的：绘制时按面积从大到小叠，小块天然盖住大块，遮挡关系自动正确。
    挖洞用 evenodd 极易算错（曾导致大片白洞），只描外轮廓最稳。
    """
    cnts, _hier = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    out = []
    for c in cnts:
        area = cv2.contourArea(c)
        if area < min_area:
            continue
        ap = cv2.approxPolyDP(c, eps, True)
        if len(ap) < min_pts:
            continue
        out.append((ap.reshape(-1, 2).astype(np.float64), area))
    return out


def build_svg(img_bgr, labels, palette_bgr, min_area=6.0, eps=0.8,
              progress=None):
    """按色板逐色生成 SVG 文本。labels 为 HxW 的色板索引，palette_bgr 为 Nx3 BGR。

    关键：按「该色总面积从大到小」顺序绘制。大面积色先铺底，小面积细节后盖上去，
    否则小色块会被后来的大色块盖掉（曾导致大片白洞）。
    """
    h, w = labels.shape
    # 先算每个色的总面积，决定绘制顺序
    areas = np.bincount(labels.ravel(), minlength=palette_bgr.shape[0])
    order = np.argsort(-areas)  # 从大到小
    parts = ['<svg data-engine="v9q" xmlns="http://www.w3.org/2000/svg" '
             'version="1.1" width="%d" height="%d" viewBox="0 0 %d %d">' % (w, h, w, h)]
    n_paths = 0
    used_colors = 0
    for ci in order:
        if areas[ci] == 0:
            continue
        mask = (labels == ci).astype(np.uint8)
        # 外扩 1px：让相邻色块互相咬合，盖住描边时产生的缝（不然放大看是一张白网）
        mask = cv2.dilate(mask, np.ones((3, 3), np.uint8), iterations=1)
        polys = mask_to_paths(mask * 255, min_area=min_area, eps=eps)
        if not polys:
            continue
        b, g, r = [int(x) for x in palette_bgr[ci]]
        col = "#%02x%02x%02x" % (r, g, b)
        d_parts = []
        for pts, area in polys:
            seg = "M%s %s" % (_fmt(pts[0][0]), _fmt(pts[0][1]))
            for x, y in pts[1:]:
                seg += "L%s %s" % (_fmt(x), _fmt(y))
            seg += "Z"
            d_parts.append(seg)
        if d_parts:
            parts.append('<path d="%s" fill="%s"/>' % (" ".join(d_parts), col))
            n_paths += 1
            used_colors += 1
        if progress and n_paths % 32 == 0:
            progress("逐色描轮廓 第 %d 色…" % n_paths)
    parts.append("</svg>")
    return "\n".join(parts), n_paths, used_colors


def quantize_labels(img_bgr, n_colors, chroma_boost=0.3, prefilter=0,
                    sample_scale=0.5, detail_weight=False):
    """复用 quant_svg 的 OKLab k-means，返回 (labels, palette_bgr)。"""
    import sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import quant_svg as q
    work = img_bgr
    if prefilter:
        work = cv2.bilateralFilter(img_bgr, prefilter, 28, 8)
    rgb = cv2.cvtColor(work, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
    h, w = rgb.shape[:2]
    lab = q._srgb_to_oklab(rgb)
    if sample_scale < 1.0:
        small = cv2.resize(lab, (max(1, int(w * sample_scale)), max(1, int(h * sample_scale))),
                           interpolation=cv2.INTER_AREA)
    else:
        small = lab
    wts = q._detail_weights(work, sample_scale) if detail_weight else None
    centers = q.build_palette(small, n_colors, weights=wts, chroma_boost=chroma_boost)
    labels, _ = q.assign(lab, centers, chroma_boost=chroma_boost)
    # 中心转回 RGB
    pal_rgb = q._oklab_to_srgb_uint8(centers.reshape(-1, 1, 3)).reshape(-1, 3)
    pal_bgr = cv2.cvtColor(pal_rgb.reshape(-1, 1, 3), cv2.COLOR_RGB2BGR).reshape(-1, 3)
    return labels, pal_bgr


def trace(src, dst, n_colors=128, chroma_boost=0.3, prefilter=5,
          sample_scale=0.4, min_area=6.0, eps=0.8, progress=None):
    t0 = time.time()
    bgr = _read_bgr(src)
    labels, pal = quantize_labels(bgr, n_colors, chroma_boost=chroma_boost,
                                  prefilter=prefilter, sample_scale=sample_scale)
    svg, n_paths, n_colors_used = build_svg(bgr, labels, pal, min_area=min_area,
                                            eps=eps, progress=progress)
    open(dst, "w", encoding="utf-8", newline="\n").write(svg)
    return dict(colors=n_colors_used, paths=n_paths,
                bytes=os.path.getsize(dst), seconds=round(time.time() - t0, 1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--colors", type=int, default=128)
    ap.add_argument("--chroma-boost", type=float, default=0.3)
    ap.add_argument("--prefilter", type=int, default=5)
    ap.add_argument("--sample-scale", type=float, default=0.4)
    ap.add_argument("--min-area", type=float, default=6.0)
    ap.add_argument("--eps", type=float, default=0.8)
    a = ap.parse_args()
    r = trace(a.src, a.dst, a.colors, a.chroma_boost, a.prefilter,
              a.sample_scale, a.min_area, a.eps)
    print("色数=%d 路径=%d 大小=%.2fMB 耗时=%.1fs"
          % (r["colors"], r["paths"], r["bytes"] / 1048576.0, r["seconds"]))


if __name__ == "__main__":
    main()
