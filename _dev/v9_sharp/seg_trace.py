# -*- coding: utf-8 -*-
"""区域分割描摹器（v10）：均值漂移压平渐变 -> 逐区域描硬边轮廓。

为什么换路线（2026-12-01 实测结论）：
  - vtracer 各参数都试过：瞳孔/高光/细睫毛全部被并进邻近色块，眼睛成一团紫。
  - 逐像素限色 + 逐色描轮廓：细节回来了，但渐变区被切成马赛克碎块（一脸花斑）。
  - 降低分辨率再描：色块变成塔状方块，更糊。
  - 反过来看嘻嘻宝（143 色）：它是「简化」而不是「忠实描摹」——眼睛只有 3~4 块
    硬边大色块，高光睫毛全丢，观感反而清楚。
  所以「清楚」的本质是：**形状干净的色块 + 锐利边界**，不是像素级细节。

本模块的做法：
  1) pyrMeanShiftFiltering 把渐变压成一块块同色的「平台」（保边界的去噪）；
  2) 平台色聚类到目标色数（面积加权，大块主色优先）；
  3) 每个区域描一条实心 path，按面积从大到小叠放（后画的小块盖住大块，
     不挖洞，所以不会出现白色空洞）；
  4) 轮廓用「保拐角 + Catmull-Rom」转曲线，曲线本来就是矢量硬边，放大不毛。
"""
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "v8_truth"))
from q2_trace import _contour_to_path, _corner_flags


def _oklab(rgb):
    r, g, b = rgb[..., 0] / 255.0, rgb[..., 1] / 255.0, rgb[..., 2] / 255.0
    l = 0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b
    m = 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b
    s = 0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b
    l_, m_, s_ = np.cbrt(l), np.cbrt(m), np.cbrt(s)
    L = 0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_
    A = 1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_
    B = 0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_
    return np.stack([L, A, B], axis=-1).astype(np.float32)


def mean_shift(bgr, sp=10, sr=25):
    return cv2.pyrMeanShiftFiltering(
        bgr, sp, sr, maxLevel=1,
        termcrit=(cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 5, 1))


def platform_labels(bgr):
    """把 mean-shift 结果压成「平台编号图」+ 平台颜色表 + 平台像素数。"""
    h, w = bgr.shape[:2]
    b, g, r = bgr[..., 0].astype(np.int64), bgr[..., 1].astype(np.int64), bgr[..., 2].astype(np.int64)
    key = (r << 16) | (g << 8) | b
    uk, inv = np.unique(key.ravel(), return_inverse=True)
    lab = inv.reshape(h, w).astype(np.int32)
    n = len(uk)
    pal = np.stack([(uk >> 16) & 255, (uk >> 8) & 255, uk & 255], axis=-1).astype(np.float32)
    cnt = np.bincount(lab.ravel(), minlength=n).astype(np.float64)
    return lab, pal, cnt


def merge_palette(lab, pal, cnt, colors, chroma_boost=0.35, seed=0):
    """按面积加权把平台色合并到 colors 个色（OKLab k-means）。返回新标签与色板。"""
    n = len(pal)
    if colors >= n:
        return lab, pal
    lab_ok = _oklab(pal.reshape(-1, 3))
    w = cnt / cnt.sum()
    rng = np.random.RandomState(seed)
    take = min(300000, max(4000, n * 100))
    sidx = rng.choice(n, take, replace=True, p=w)
    sample = lab_ok[sidx].copy()
    sample[:, 0] *= chroma_boost
    from scipy.cluster.vq import kmeans2
    cent, _ = kmeans2(sample, colors, minit="++", iter=40, seed=seed)
    cent[:, 0] /= chroma_boost
    ls = lab_ok.copy(); ls[:, 0] *= chroma_boost
    cs = cent.copy(); cs[:, 0] *= chroma_boost
    d2 = (ls ** 2).sum(1)[:, None] - 2 * ls @ cs.T + (cs ** 2).sum(1)[None, :]
    assign = d2.argmin(1).astype(np.int32)
    newlab = assign[lab]
    # 新色板：用被归入该色的平台做面积加权平均，保证颜色真实（不会发白）
    newpal = np.zeros((colors, 3), np.float32)
    for k in range(colors):
        sel = assign == k
        if not sel.any():
            continue
        ww = cnt[sel]
        newpal[k] = (pal[sel] * ww[:, None]).sum(0) / ww.sum()
    return newlab, newpal


def merge_tiny(lab, colors, min_area=24):
    """面积过小的连通块并进周围最多的颜色（只并小块，大色块与五官不动）。"""
    from scipy import ndimage
    h, w = lab.shape
    todo = np.zeros((h, w), bool)
    for ci in range(colors):
        mask = (lab == ci).astype(np.uint8)
        if not mask.any():
            continue
        n, cc, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
        area_of = np.take(stats[:, cv2.CC_STAT_AREA], cc)
        todo |= (area_of < min_area) & (cc > 0)
    if not todo.any():
        return lab, 0
    ind = ndimage.distance_transform_edt(todo, return_distances=False, return_indices=True)
    out = lab.copy()
    out[todo] = out[tuple(ind[:, todo])]
    return out, int(todo.sum())


def seg_to_svg(lab, pal, scale=2, eps=0.8, cos_thr=0.30, min_area=8.0, grow=1):
    """每个颜色画成实心 path，按面积从大到小叠放。

    grow：每个色块的掩膜先向外扩这么多像素（工作分辨率下）。为什么必须扩：
      相邻区域的轮廓都贴在像素边界上，中间会留 1px 白缝，放大后就是一张白网格。
      外扩 1px 让相邻块互相咬合，后画的小块盖住重叠部分，缝就没了。
    """
    hh, ww = lab.shape
    if scale > 1:
        lab = cv2.resize(lab.astype(np.int32), None, fx=scale, fy=scale,
                         interpolation=cv2.INTER_NEAREST)
    h2, w2 = lab.shape
    areas = np.bincount(lab.ravel(), minlength=len(pal))
    order = np.argsort(-areas)
    kern = np.ones((2 * grow + 1, 2 * grow + 1), np.uint8) if grow > 0 else None
    parts = ['<svg data-engine="v10" xmlns="http://www.w3.org/2000/svg" version="1.1" '
             'width="%d" height="%d" viewBox="0 0 %d %d">' % (ww, hh, w2, h2)]
    n_path = 0
    for ci in order:
        if areas[ci] == 0:
            continue
        mask = (lab == ci).astype(np.uint8)
        if kern is not None:
            mask = cv2.dilate(mask, kern, iterations=1)
        cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        pieces = []
        for c in cnts:
            if cv2.contourArea(c) < min_area * scale * scale:
                continue
            ap = cv2.approxPolyDP(c, eps * scale, True)
            if len(ap) < 3:
                continue
            pts = ap.reshape(-1, 2).astype(np.float64)
            pieces.append(_contour_to_path(pts, _corner_flags(pts, cos_thr)))
        if not pieces:
            continue
        rr, gg, bb = [int(round(v)) for v in pal[ci]]   # platform_labels 存的是 RGB
        parts.append('<path d="%s" fill="#%02x%02x%02x"/>' % ("".join(pieces), rr, gg, bb))
        n_path += 1
    parts.append("</svg>")
    return "".join(parts), n_path


def trace(src, dst, colors=160, sp=10, sr=25, min_island=24, eps=0.8,
          supersample=2, chroma_boost=0.35, progress=None):
    bgr = cv2.imdecode(np.fromfile(str(src), np.uint8), cv2.IMREAD_COLOR)
    if progress:
        progress("均值漂移压平渐变（sp=%d sr=%d）…" % (sp, sr))
    ms = mean_shift(bgr, sp, sr)
    lab, pal, cnt = platform_labels(ms)
    if progress:
        progress("平台色 %d 个 → 合并到 %d 色" % (len(pal), colors))
    lab, pal = merge_palette(lab, pal, cnt, colors, chroma_boost)
    lab, nfix = merge_tiny(lab, colors, min_island)
    if progress:
        progress("小碎块并入邻居：%d 像素" % nfix)
    svg, n = seg_to_svg(lab, pal, supersample, eps)
    Path(dst).write_text(svg, encoding="utf-8", newline="\n")
    return dict(platforms=len(cnt), colors=colors, paths=n,
                bytes=len(svg.encode("utf-8")))


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--colors", type=int, default=160)
    ap.add_argument("--sp", type=int, default=10)
    ap.add_argument("--sr", type=int, default=25)
    ap.add_argument("--min-island", type=int, default=24)
    ap.add_argument("--eps", type=float, default=0.8)
    ap.add_argument("--supersample", type=int, default=2)
    a = ap.parse_args()
    r = trace(a.src, a.dst, a.colors, a.sp, a.sr, a.min_island, a.eps, a.supersample)
    print(r)


if __name__ == "__main__":
    main()
