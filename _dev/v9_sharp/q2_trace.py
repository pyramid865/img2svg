# -*- coding: utf-8 -*-
"""确定性描摹器（v9q）：限色图 -> 轮廓 -> 圆滑曲线 -> SVG，颜色一个都不改。

为什么自己写（2026-12-01 实测）：
  vtracer 在描摹时会自己重新配色，蓝色镜框被洗成淡紫、深色被提亮，
  眼睛/嘴唇的对比就这么没了（stacked / cutout 两种分层都一样）。
  既然限色图本身是准的，那就按色板逐色取轮廓，颜色原样输出。

做法：
  1) 逐色二值掩膜 -> RETR_CCOMP 取「外轮廓 + 洞」，用 evenodd 正确挖洞；
  2) 轮廓点做「保拐角」的 Catmull-Rom 平滑（转角尖的保持尖，其余变圆顺）；
  3) 外扩 1px（工作分辨率下）让相邻色块互相咬合，消灭白缝；
  4) 按该色总面积从大到小叠放，保证遮挡关系对。

CLI: python q2_trace.py 输入图 输出.svg --colors 160 [--supersample 2]
"""
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "v8_truth"))


def _fmt(v):
    s = "%.1f" % v
    return s[:-2] if s.endswith(".0") else s


def _corner_flags(pts, cos_thr=0.30):
    """判断每个点是不是「尖角」：相邻两边夹角太尖就当拐角，不做平滑。"""
    n = len(pts)
    corner = np.zeros(n, bool)
    for i in range(n):
        a = pts[i] - pts[i - 1]
        b = pts[(i + 1) % n] - pts[i]
        na, nb = np.linalg.norm(a), np.linalg.norm(b)
        if na < 1e-6 or nb < 1e-6:
            corner[i] = True
            continue
        c = float(np.dot(a, b) / (na * nb))
        corner[i] = c < cos_thr        # cos 小 = 转得急 = 尖角
    return corner


def _contour_to_path(pts, corner):
    """闭合折线 -> SVG path（拐角处走直线，其余走 Catmull-Rom 转三次贝塞尔）。"""
    n = len(pts)
    d = ["M%s %s" % (_fmt(pts[0][0]), _fmt(pts[0][1]))]
    for i in range(n):
        p0 = pts[(i - 1) % n]
        p1 = pts[i]
        p2 = pts[(i + 1) % n]
        p3 = pts[(i + 2) % n]
        if corner[i] or corner[(i + 1) % n]:
            # 至少一端是尖角：这一小段直接拉直线，保住锐利轮廓
            d.append("L%s %s" % (_fmt(p2[0]), _fmt(p2[1])))
        else:
            c1 = p1 + (p2 - p0) / 6.0
            c2 = p2 - (p3 - p1) / 6.0
            d.append("C%s %s %s %s %s %s" % (
                _fmt(c1[0]), _fmt(c1[1]), _fmt(c2[0]), _fmt(c2[1]),
                _fmt(p2[0]), _fmt(p2[1])))
    d.append("Z")
    return "".join(d)


def _shape_paths(mask, eps, cos_thr, min_area):
    """掩膜 -> [(外轮廓+洞的合成 path, 面积)]"""
    cnts, hier = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if hier is None:
        return []
    hier = hier[0]
    out = []
    for i, c in enumerate(cnts):
        if hier[i][3] != -1:            # 只从最外层开始
            continue
        area = cv2.contourArea(c)
        if area < min_area:
            continue
        pieces = []
        ap = cv2.approxPolyDP(c, eps, True)
        if len(ap) >= 3:
            pts = ap.reshape(-1, 2).astype(np.float64)
            pieces.append(_contour_to_path(pts, _corner_flags(pts, cos_thr)))
        j = hier[i][2]
        while j != -1:                   # 洞
            hc = cnts[j]
            if cv2.contourArea(hc) > min_area * 0.5:
                hp = cv2.approxPolyDP(hc, eps, True)
                if len(hp) >= 3:
                    hpts = hp.reshape(-1, 2).astype(np.float64)
                    pieces.append(_contour_to_path(hpts, _corner_flags(hpts, cos_thr)))
            j = hier[j][0]
        if pieces:
            out.append(("".join(pieces), area))
    return out


def build_svg(labels, palette_rgb, scale=1, w=None, h=None,
              eps=1.0, cos_thr=0.30, min_area=6.0, dilate=1, progress=None):
    """labels: HxW 色板索引；palette_rgb: Nx3 RGB（0-255）。scale=工作放大倍数。"""
    lab = labels
    if scale > 1:
        lab = cv2.resize(labels.astype(np.uint8), None, fx=scale, fy=scale,
                         interpolation=cv2.INTER_NEAREST)
    hh, ww = lab.shape
    if w is None:
        w, h = ww // scale, hh // scale
    areas = np.bincount(lab.ravel(), minlength=len(palette_rgb))
    order = np.argsort(-areas)
    parts = ['<svg data-engine="v9q" xmlns="http://www.w3.org/2000/svg" version="1.1" '
             'width="%d" height="%d" viewBox="0 0 %d %d">' % (w, h, ww, hh)]
    k = 3 if dilate > 0 else 0
    kern = np.ones((2 * dilate + 1, 2 * dilate + 1), np.uint8) if dilate else None
    n_path = 0
    for ci in order:
        if areas[ci] == 0:
            continue
        mask = (lab == ci).astype(np.uint8)
        if kern is not None:
            mask = cv2.dilate(mask, kern, iterations=1)
        shapes = _shape_paths(mask * 255, eps, cos_thr, min_area * scale * scale)
        if not shapes:
            continue
        r, g, b = [int(v) for v in palette_rgb[ci]]
        d = " ".join(s[0] for s in shapes)
        parts.append('<path d="%s" fill="#%02x%02x%02x" fill-rule="evenodd"/>' % (d, r, g, b))
        n_path += 1
        if progress and n_path % 20 == 0:
            progress("已描 %d 色" % n_path)
    parts.append("</svg>")
    # 注意：viewBox 用工作分辨率，width/height 用原始尺寸，
    # 浏览器/渲染器会自动按 viewBox 缩回来，不需要再套 scale() 分组。
    return "".join(parts), n_path


def merge_small_islands(labels, min_area=20, progress=None):
    """把「孤立小岛」并进最近的邻居颜色。

    为什么要这步：逐像素限色会在皮肤/渐变区留下 1~2 像素的孤立色点（同一片皮肤被
    分到几个几乎一样的色档，像素随机跳来跳去）。栅格图看不出来，但描成矢量后每个
    小岛都是硬边色块，就变成一脸芝麻点。这里只并「面积太小的连通块」，
    大色块和五官轮廓一点不动 —— 与 v8「大范围合并色块」完全不同。
    """
    from scipy import ndimage
    h, w = labels.shape
    todo = np.zeros((h, w), bool)
    n_lab = int(labels.max()) + 1
    for ci in range(n_lab):
        mask = (labels == ci).astype(np.uint8)
        if not mask.any():
            continue
        n, cc, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
        # 向量化：每个像素查自己所属块的面积，小于阈值的整块标记（不要逐块比对，太慢）
        area_of_px = np.take(stats[:, cv2.CC_STAT_AREA], cc)
        todo |= (area_of_px < min_area) & (cc > 0)
    if not todo.any():
        return labels, 0
    # 用最近的非小岛像素颜色填进去（一遍距离变换搞定，不会有空腔）
    ind = ndimage.distance_transform_edt(todo, return_distances=False, return_indices=True)
    out = labels.copy()
    out[todo] = out[tuple(ind[:, todo])]
    if progress:
        progress("小岛合并：%d 像素" % int(todo.sum()))
    return out, int(todo.sum())


def quantize_refined(bgr, total=160, seed_colors=None, extra_ratio=0.25,
                     chroma_boost=1.0, sample_scale=0.5, rounds=2, progress=None):
    """带「误差补偿」的限色：先给一份基础色板，再把分得最差的像素单独补色档。

    为什么需要：全局 k-means 是按「像素多少」分配色档的。这张图背景大片纯白占了巨大
    面积，肤色只占很小一块、变化又细微，结果肤色分不到色档，只能归到最近的白色 →
    脸上出现白斑。补偿做法：算出每个像素的色差，把误差最大的那批像素再聚一遍，
    新色档专补这些区域（脸、发丝的高光），总色数不变。
    """
    import quant_svg
    import cv2 as _cv
    rgb = _cv.cvtColor(bgr, _cv.COLOR_BGR2RGB).astype(np.float32) / 255.0
    lab = quant_svg._srgb_to_oklab(rgb)
    h, w = lab.shape[:2]
    small = _cv.resize(lab, (max(1, int(w * sample_scale)), max(1, int(h * sample_scale))),
                       interpolation=_cv.INTER_AREA)
    wts = quant_svg._detail_weights(bgr, sample_scale)
    k0 = seed_colors or int(total * (1 - extra_ratio))
    centers = quant_svg.build_palette(small, k0, seed=0, weights=wts,
                                      chroma_boost=chroma_boost)
    for r in range(rounds):
        idx, lab_q = quant_svg.assign(lab, centers, chroma_boost=chroma_boost)
        err = np.linalg.norm((lab - lab_q) * np.array([1.0, 1.0, 1.0], np.float32), axis=-1)
        thr = np.percentile(err, 90)
        bad = err > max(thr, 0.02)
        if bad.sum() < 500:
            break
        # 误差大的像素重新聚成 extra 个色档，补进色板
        extra = max(4, (total - len(centers)) // max(1, rounds - r))
        pix = lab[bad].reshape(-1, 3)
        if pix.shape[0] > 120000:
            sel = np.random.RandomState(r).choice(pix.shape[0], 120000, replace=False)
            pix = pix[sel]
        from scipy.cluster.vq import kmeans2
        cen, _ = kmeans2(pix.astype(np.float32), min(extra, max(4, pix.shape[0] // 50)),
                         minit="++", iter=20, seed=r)
        centers = np.vstack([centers, cen.astype(np.float32)])
        if progress:
            progress("误差补偿第 %d 轮：补 %d 色（总分 %.0f%% 像素）"
                     % (r + 1, len(cen), bad.mean() * 100))
    idx, lab_q = quant_svg.assign(lab, centers, chroma_boost=chroma_boost)
    pal = quant_svg._oklab_to_srgb_uint8(centers.reshape(-1, 1, 3)).reshape(-1, 3)
    return idx, pal


def trace_image(src, dst, colors=160, scale=2, eps=1.0, prefilter=0,
                chroma_boost=0.2, merge_min_area=20, ms_sp=0, ms_sr=18,
                refined=True, progress=None):
    """整条流水线：读图 -> 限色(拿到索引图) -> 描轮廓 -> 写 SVG。"""
    import quant_svg
    import cv2 as _cv
    import time
    t0 = time.time()
    bgr = quant_svg._read_bgr(str(src))
    work = bgr
    if ms_sp and ms_sp > 0:
        # 均值漂移：把颜色相近的相邻像素吸成一片，同时保住强边界（眼睛/镜框不会被抹掉）
        work = _cv.pyrMeanShiftFiltering(work, ms_sp, ms_sr, maxLevel=1,
                                         termcrit=(_cv.TERM_CRITERIA_EPS +
                                                   _cv.TERM_CRITERIA_MAX_ITER, 5, 1))
    if prefilter and prefilter > 0:
        work = _cv.bilateralFilter(work, prefilter, 28, 8)
    rgb = _cv.cvtColor(work, _cv.COLOR_BGR2RGB).astype(np.float32) / 255.0
    lab = quant_svg._srgb_to_oklab(rgb)
    if refined:
        idx, pal = quantize_refined(work, total=colors, chroma_boost=chroma_boost,
                                    rounds=2, progress=progress)
    else:
        h, w = lab.shape[:2]
        small = _cv.resize(lab, (max(1, int(w * 0.5)), max(1, int(h * 0.5))),
                           interpolation=_cv.INTER_AREA)
        wts = quant_svg._detail_weights(work, 0.5)
        centers = quant_svg.build_palette(small, colors, seed=0, weights=wts,
                                          chroma_boost=chroma_boost)
        idx, _lab_q = quant_svg.assign(lab, centers, chroma_boost=chroma_boost)
        pal = quant_svg._oklab_to_srgb_uint8(centers.reshape(-1, 1, 3)).reshape(-1, 3)
    n_used = len(np.unique(idx))
    if progress:
        progress("限色完成：%d 色（%.1fs）" % (n_used, time.time() - t0))
    if merge_min_area and merge_min_area > 0:
        idx, _nm = merge_small_islands(idx, merge_min_area, progress)
    svg, npth = build_svg(idx, pal, scale=scale, eps=eps * scale, min_area=6.0,
                          dilate=scale, progress=progress)
    Path(dst).write_text(svg, encoding="utf-8", newline="\n")
    return dict(colors=n_used, paths=npth, bytes=len(svg.encode("utf-8")),
                seconds=round(time.time() - t0, 1))


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--colors", type=int, default=160)
    ap.add_argument("--supersample", type=int, default=2)
    ap.add_argument("--eps", type=float, default=1.0)
    ap.add_argument("--prefilter", type=int, default=0)
    a = ap.parse_args()
    r = trace_image(a.src, a.dst, a.colors, a.supersample, a.eps, a.prefilter)
    print("色%d 路径%d 体积%.2fMB 耗时%.1fs"
          % (r["colors"], r["paths"], r["bytes"] / 1048576.0, r["seconds"]))


if __name__ == "__main__":
    main()
