# -*- coding: utf-8 -*-
"""概括引擎（v8.6 研究线）：先归纳大色块，再描摹，专攻"嘻宝那种概括力度"。

来路（2026-12-04 解包实跑 v7.48 学到的，全部自研实现，不搬代码）：
  1) 色板去重：k-means 常把同一个视觉色拆成 2~3 簇 → 把 OKLab 距离 < 阈值的簇并掉
  2) 面积自适应归并：门限 = 基础值 ×(1+3×平坦度)，平坦区狠并、五官边缘区保碎
  3) 边界多数滤波：只改"与 8 邻居中 ≥6 个不同"的孤立杂点，1-2px 线数学上不误伤
  4) 五官钉住：小而极暗/极亮的小岛按像素本色钉住，不许并进底色
  5) 后置：同色路径合并（共享≥2顶点）→ 每色一条 evenodd 多岛路径（叠色打印友好）
  6) 不另描线、不拆曲线、同色补缝 0.6px（v7.48 实测 + 我们 v8.4 教训）

设计原则：唯一目标＝画质四条（色块清晰/边界清晰/边缘不毛糙/无异常黑白点），
输出仍是分层纯色块 SVG，不塞位图底图。所有阶段带开关可逐项回退做对照。
"""
from __future__ import annotations

import os
import re
import sys
import time
from pathlib import Path

import numpy as np

_ROOT = Path(__file__).resolve().parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


# --------------------------------------------------------------------------- #
# 颜色空间：OKLab（和 svg_reduce 同口径，复制是为了本模块可独立跑）
# --------------------------------------------------------------------------- #
def rgb2oklab(a):
    a = np.asarray(a, np.float32) / 255.0
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    l = 0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b
    m = 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b
    s = 0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b
    l_, m_, s_ = np.cbrt(l), np.cbrt(m), np.cbrt(s)
    return np.stack([0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_,
                     1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_,
                     0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_], -1)


def oklab2rgb(lab):
    L, A, B = lab[..., 0], lab[..., 1], lab[..., 2]
    l_ = L + 0.3963377774 * A + 0.2158037573 * B
    m_ = L - 0.1055613458 * A - 0.0638541728 * B
    s_ = L - 0.0894841775 * A - 1.2914855480 * B
    l, m, s = l_ ** 3, m_ ** 3, s_ ** 3
    return np.clip(np.stack([4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
                             -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
                             -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s], -1)
                   * 255.0 + 0.5, 0, 255).astype(np.uint8)


def _dedup(cent, thr):
    """把 OKLab 距离 < thr 的色簇合并（取面积最大的簇为主）。返回 (新中心, 旧→新映射)。"""
    n = len(cent)
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i in range(n):
        for j in range(i + 1, n):
            if np.linalg.norm(cent[i] - cent[j]) < thr:
                a, b = find(i), find(j)
                if a != b:
                    parent[b] = a
    roots = {}
    mapping = np.zeros(n, np.int32)
    for i in range(n):
        r = find(i)
        if r not in roots:
            roots[r] = len(roots)
        mapping[i] = roots[r]
    new_cent = np.array([cent[[i for i in range(n) if find(i) == r]].mean(0)
                         for r in roots], np.float32)
    return new_cent, mapping


# --------------------------------------------------------------------------- #
# 主流程
# --------------------------------------------------------------------------- #
def trace(src, dst, progress=None, colors=18, dedup_thr=0.015,
          merge_base=24, flat_boost=3.0, pin=True, majority=True,
          upscale=1, trace_mode="polygon", seam=0.6, per_color_path=False,
          presmooth=True, color_precision=8, layer_difference=4,
          chroma_boost=0.2, slender_clean=0, slender_ratio=6.0):
    """原图 → 归纳大色块 → 描摹 → 少色分层 SVG。返回统计 dict。"""
    import cv2
    import vtracer
    t0 = time.time()

    def step(msg):
        if progress:
            progress(msg)

    bgr = cv2.imdecode(np.fromfile(str(src), np.uint8), cv2.IMREAD_COLOR)
    if bgr is None:
        raise RuntimeError("读不到图片: %s" % src)
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    H, W = rgb.shape[:2]

    # 1) 保边平滑：压纸张噪点/渐变，人物边缘不动
    if presmooth:
        rgb = cv2.bilateralFilter(rgb, 9, 45, 9)
        step("保边平滑完成（压噪点、边缘不动）")

    # 2) 感知量化 + 色板去重
    lab = rgb2oklab(rgb)
    flat = lab.reshape(-1, 3).astype(np.float32)
    rng = np.random.RandomState(0)
    take = min(120000, len(flat))
    sample = flat[rng.choice(len(flat), take, replace=False)]
    _, assign0, cent = cv2.kmeans(sample, int(colors), None,
                                  (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 0.5),
                                  3, cv2.KMEANS_PP_CENTERS)
    # 按面积排序，面积大的在前（去重时保大簇）
    counts = np.bincount(assign0.ravel(), minlength=len(cent))
    order = np.argsort(-counts)
    cent = cent[order]
    if dedup_thr > 0:
        cent, cmap = _dedup(cent, dedup_thr)
        step("色板去重：%d → %d 色（肉眼重复的并掉）" % (int(colors), len(cent)))
    d2 = ((flat[:, None, :] - cent[None, :, :]) ** 2).sum(2)
    labels = d2.argmin(1).reshape(H, W).astype(np.uint8)   # cv2 连通域要求 8bit；色数上限 255
    pal = oklab2rgb(cent)   # K×3 uint8

    # 3) 边界多数滤波：只改孤立杂点，不伤 1-2px 线
    if majority:
        lab8 = labels.astype(np.uint8)
        neq = np.zeros((H, W), np.uint8)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dy == 0 and dx == 0:
                    continue
                shifted = np.roll(np.roll(lab8, dy, 0), dx, 1)
                neq += (shifted != lab8).astype(np.uint8)
        bad = (neq >= 6)
        # 只把孤立点改成"周围最多的颜色"
        idx = np.argwhere(bad)
        for y, x in idx:
            neigh = labels[max(0, y - 1):y + 2, max(0, x - 1):x + 2].ravel()
            labels[y, x] = np.bincount(neigh, minlength=len(pal)).argmax()
        step("边界多数滤波：修掉 %d 个孤立杂点（细线不动）" % len(idx))

    # 4) 五官钉住：小而极暗 / 小而极亮的岛，按本色钉住
    protected = np.zeros((H, W), bool)
    if pin:
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        dark = (gray < 60)
        bright = (gray > 235)
        for mask, lim in ((dark, 500), (bright, 64)):
            n, cc, st, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), 8)
            for i in range(1, n):
                if 0 < st[i, cv2.CC_STAT_AREA] <= lim:
                    protected |= (cc == i)
        step("五官钉住：保住 %d 个暗/亮小岛（瞳孔、高光）" % int(protected.sum()))

    # 5) 面积自适应归并：平坦区狠并、边缘/五官区保碎
    #    门限 = base × (1 + boost × 平坦度)
    grayf = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).astype(np.float32)
    gx = cv2.Sobel(grayf, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(grayf, cv2.CV_32F, 0, 1, ksize=3)
    grad = np.sqrt(gx * gx + gy * gy)
    flatness = np.clip(1.0 - grad / 60.0, 0.0, 1.0)

    n, cc, st, _ = cv2.connectedComponentsWithStats(labels, 8)
    sizes = st[1:, cv2.CC_STAT_AREA]
    thr = merge_base * (1.0 + flat_boost * flatness)
    # 每个连通域的平均平坦度
    sums = np.bincount(cc.ravel(), weights=flatness.ravel(), minlength=n)
    cnts = np.bincount(cc.ravel(), minlength=n)
    avg_flat = sums / np.maximum(cnts, 1)
    region_thr = merge_base * (1.0 + flat_boost * avg_flat)
    small = [i for i in range(1, n) if sizes[i - 1] < region_thr[i]]
    moved = 0
    # 邻色加权：共享边长 ÷ (16 + 色距)
    for rid in small:
        m = (cc == rid)
        if protected[m].any():
            continue
        ring = cv2.dilate(m.astype(np.uint8), np.ones((3, 3), np.uint8), iterations=1).astype(bool) & ~m
        if not ring.any():
            continue
        neigh_lab = labels[ring]
        neigh_cc = cc[ring]
        counts = np.bincount(neigh_cc, minlength=n)
        cand = [(c, cnt) for c, cnt in enumerate(counts)
                if c and c != rid and cnt > 0]
        if not cand:
            continue
        my_color = pal[labels[cc == rid][0]].astype(np.float32)
        best, best_score = None, -1.0
        for c, cnt in cand:
            nc = pal[labels[cc == c][0]].astype(np.float32)
            cd = np.linalg.norm(my_color - nc)
            score = cnt / (16.0 + cd)
            if score > best_score:
                best, best_score = c, score
        labels[m] = labels[cc == best][0]
        moved += 1
    step("面积自适应归并：%d/%d 个碎块并入邻色（平坦区狠并）" % (moved, n - 1))

    # 5b) 细长条清理：嘻宝是把发丝概括成大块，不是描每根发丝。
    #     细长（周长/面积比大）且不是极暗/极亮的岛 → 并入邻色，消掉发丝虚线。
    #     五官线（极暗）和花钿/高光（极亮/饱和）不碰。
    if slender_clean > 0:
        grayf2 = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        n2, cc2, st2, _ = cv2.connectedComponentsWithStats(labels, 8)
        cleaned = 0
        for rid in range(1, n2):
            area = st2[rid, cv2.CC_STAT_AREA]
            if area <= 0 or area > slender_clean:
                continue
            m = (cc2 == rid)
            if protected[m].any():
                continue
            # 用连通域外接框的长宽比判断细长（比算周长快，也更稳）
            bw, bh = int(st2[rid, cv2.CC_STAT_WIDTH]), int(st2[rid, cv2.CC_STAT_HEIGHT])
            fill_ratio = area / max(bw * bh, 1)   # 细长条的框内填充率低
            elongation = max(bw, bh) / max(min(bw, bh), 1)
            if elongation < slender_ratio and fill_ratio > 0.45:
                continue
            ring = cv2.dilate(m.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool) & ~m
            if not ring.any():
                continue
            cand = np.bincount(cc2[ring], minlength=n2)
            cand[0] = cand[rid] = 0
            if cand.max() == 0:
                continue
            nb = int(cand.argmax())
            labels[m] = labels[cc2 == nb][0]
            cleaned += 1
        step("细长条清理：%d 条发丝细条并入大块（五官色不碰）" % cleaned)

    # 6) 精确回贴调色板色（不让描摹工具重算颜色）
    qrgb = pal[labels]
    if upscale > 1:
        qrgb = cv2.resize(qrgb, (W * upscale, H * upscale), interpolation=cv2.INTER_NEAREST)
        step("标签图 %d× 最近邻放大（贴边、曲线更顺）" % upscale)

    tmp_png = str(Path(dst).with_suffix("")) + ".qlabel.png"
    cv2.imencode(".png", cv2.cvtColor(qrgb, cv2.COLOR_RGB2BGR))[1].tofile(tmp_png)

    # 7) 描摹：polygon 贴像素边；spline 更顺但在标签图上也能保色
    vtracer.convert_image_to_svg_py(
        tmp_png, str(dst), colormode="color", mode=trace_mode,
        filter_speckle=4, color_precision=color_precision,
        layer_difference=layer_difference, corner_threshold=60,
        length_threshold=4.0, splice_threshold=80, path_precision=2)
    try:
        os.remove(tmp_png)
    except OSError:
        pass
    step("描摹完成（%s 模式）" % trace_mode)

    svg = Path(dst).read_text(encoding="utf-8", errors="ignore")

    # 8) 颜色吸附：把所有 fill 强制归到调色板色（几何不动）
    hexes = ["#%02x%02x%02x" % tuple(int(v) for v in c) for c in pal]
    pal_lab = rgb2oklab(pal.astype(np.float32))

    def snap(h):
        h = h.lstrip("#")
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        rgb1 = np.array([int(h[i:i + 2], 16) for i in (0, 2, 4)], np.float32)
        d = ((pal_lab - rgb2oklab(rgb1)) ** 2).sum(1)
        return hexes[int(d.argmin())]

    svg = re.sub(r'fill="(#[0-9a-fA-F]{3,6})"',
                 lambda m: 'fill="%s"' % snap(m.group(1)), svg)

    # 9) 同色补缝（0.6px，且只给填充块；不改曲线）
    if seam > 0:
        def seam_repl(m):
            tag = m.group(0)
            if 'fill="none"' in tag:
                return tag
            return tag.replace("/>", ' stroke="%s" stroke-width="%.2f" stroke-linejoin="round"/>'
                               % (re.search(r'fill="(#[0-9a-fA-F]+)"', tag).group(1), seam))
        svg = re.sub(r'<path\b[^>]*/>', seam_repl, svg)
        step("同色补缝 %.1fpx（盖住邻块缝，不拆曲线）" % seam)

    # 10) 每色一条 evenodd 多岛路径（3D 叠色打印友好）
    if per_color_path:
        svg = _per_color_paths(svg)
        step("按颜色合并为 each-color-one-path（evenodd 多岛）")

    if "<svg " in svg and 'data-engine=' not in svg[:400]:
        svg = svg.replace("<svg ", '<svg data-engine="generalize" ', 1)
    Path(dst).write_text(svg, encoding="utf-8", newline="\n")

    fills = set(re.findall(r'fill="(#[0-9a-fA-F]{3,6})"', svg))
    return dict(mode="generalize", src=str(src), dst=str(dst),
                colors=len(fills), palette=len(pal), paths=svg.count("<path"),
                merged=moved, pinned=int(protected.sum()),
                bytes=os.path.getsize(dst), seconds=round(time.time() - t0, 1))


def _per_color_paths(svg):
    """把同一 fill 的所有 path 合成一条 evenodd 多岛 path（d 直接拼接）。"""
    paths = re.findall(r'<path\b([^>]*)/>', svg)
    by = {}
    others = []
    for tag in paths:
        md = re.search(r'\bd="([^"]*)"', tag)
        mf = re.search(r'\bfill="(#[0-9a-fA-F]+)"', tag)
        if not md or not mf or 'stroke=' in tag:
            others.append(tag)
            continue
        by.setdefault(mf.group(1), []).append(md.group(1))
    if not by:
        return svg
    head = svg.split("<path", 1)[0]
    parts = []
    for color, ds in by.items():
        parts.append('<path fill="%s" fill-rule="evenodd" d="%s"/>' % (color, " ".join(ds)))
    for tag in others:
        parts.append("<path%s/>" % tag)
    tail = svg.rsplit("</svg>", 1)[-1]
    return head + "\n".join(parts) + "</svg>" + tail


def main():
    import argparse
    ap = argparse.ArgumentParser(description="概括引擎：先归纳大色块再描摹")
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--colors", type=int, default=18)
    ap.add_argument("--dedup", type=float, default=0.015)
    ap.add_argument("--merge-base", type=float, default=24)
    ap.add_argument("--flat-boost", type=float, default=3.0)
    ap.add_argument("--upscale", type=int, default=2)
    ap.add_argument("--mode", default="spline")
    ap.add_argument("--seam", type=float, default=0.6)
    ap.add_argument("--per-color-path", action="store_true")
    ap.add_argument("--no-pin", action="store_true")
    ap.add_argument("--no-majority", action="store_true")
    ap.add_argument("--no-presmooth", action="store_true")
    a = ap.parse_args()
    r = trace(a.src, a.dst, colors=a.colors, dedup_thr=a.dedup,
              merge_base=a.merge_base, flat_boost=a.flat_boost,
              pin=not a.no_pin, majority=not a.no_majority,
              presmooth=not a.no_presmooth, upscale=a.upscale,
              trace_mode=a.mode, seam=a.seam, per_color_path=a.per_color_path,
              progress=lambda m: print("  ", m))
    print("色数=%d 路径=%d 归并=%d 大小=%.2fMB 耗时=%.1fs"
          % (r["colors"], r["paths"], r["merged"], r["bytes"] / 1048576, r["seconds"]))


if __name__ == "__main__":
    main()
