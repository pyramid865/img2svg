"""学习 Lumina-IMTVec v1.1.0 的 Stage 2F「纯 AA 边界去毛边」并做同图对照。

不依赖竞品源码，按公开判据自行实现：
  1. 只挑极窄、夹在两块大色块中间的过渡条带；
  2. 颜色必须严格落在两侧色的线性混合线段上（t 在 0.10~0.90，垂直残差 <= 0.032）；
  3. 真描边（比两侧都暗、t<0 或残差大）一律不碰。
与本地 v7.30 的「边界轻微模糊后吸附回调色板」法做同图对比。
"""
from __future__ import annotations

import os
import sys
import time

import cv2
import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, "F:/DSH-Work/workspace/img2svg")
import linefirst as lf
import printcheck as pc


def oklab(rgb01: np.ndarray) -> np.ndarray:
    r, g, b = rgb01[..., 0], rgb01[..., 1], rgb01[..., 2]
    l = 0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b
    m = 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b
    s = 0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b
    l_, m_, s_ = np.cbrt(l), np.cbrt(m), np.cbrt(s)
    return np.stack([
        0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_,
        1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_,
        0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_,
    ], -1)


def strict_aa_defringe(fill: np.ndarray):
    """返回 (新色块图, 清理区域数, 改动像素数, 各判据淘汰统计)。"""
    h, w = fill.shape[:2]
    t0 = time.time()
    # 1) 同色且 4 连通的像素算作同一个区域（vtracer 的闭合色块）
    labels = np.zeros((h, w), np.int32)
    cur = 0
    for c in np.unique(fill.reshape(-1, 3), axis=0):
        m = np.all(fill == c, axis=2)
        ncc, cc = cv2.connectedComponents(m.astype(np.uint8), connectivity=4)
        sel = cc > 0
        labels[sel] = cc[sel] + cur
        cur += ncc - 1
    n = cur
    if n < 2:
        return fill.copy(), 0, 0, {}

    # 2) 区域面积 / 周长（相邻不同色即算一条边）/ 最粗宽度（内切圆直径）
    area = np.bincount(labels.ravel(), minlength=n + 1)[1:].astype(np.float64)
    bcnt = np.zeros(n + 1, np.float64)
    pair_key = []
    for a, b in ((labels[:, :-1], labels[:, 1:]), (labels[:-1, :], labels[1:, :])):
        d = a != b
        if not d.any():
            continue
        av, bv = a[d].astype(np.int64), b[d].astype(np.int64)
        bcnt += np.bincount(av, minlength=n + 1)
        bcnt += np.bincount(bv, minlength=n + 1)
        pair_key.append((np.minimum(av, bv) * (n + 1) + np.maximum(av, bv)).astype(np.int64))
    edge = np.zeros((h, w), bool)
    edge[:, :-1] |= labels[:, :-1] != labels[:, 1:]
    edge[:, 1:] |= labels[:, :-1] != labels[:, 1:]
    edge[:-1, :] |= labels[:-1, :] != labels[1:, :]
    edge[1:, :] |= labels[:-1, :] != labels[1:, :]
    dt = cv2.distanceTransform((~edge).astype(np.uint8), cv2.DIST_L2, 3)
    maxhalf = np.zeros(n + 1, np.float32)
    np.maximum.at(maxhalf, labels.ravel(), dt.ravel())
    max_w = 2.0 * (maxhalf[1:] + 0.5)
    mean_w = 2.0 * area / np.maximum(bcnt[1:], 1.0)

    linear = max(1.0, float(np.sqrt(h * w)))
    max_aa_w = max(1.9, 0.0018 * linear)       # 最粗处不许超过画面线性尺度 0.18%
    max_aa_mean = max(1.55, 0.0014 * linear)   # 平均宽度不许超过 0.14%
    cand = (max_w <= max_aa_w) & (mean_w <= max_aa_mean)

    # 3) 每个区域的两条最长接边（找「夹在谁和谁中间」）
    if pair_key:
        keys, cnt = np.unique(np.concatenate(pair_key), return_counts=True)
        ua, ub = (keys // (n + 1)).astype(np.int32), (keys % (n + 1)).astype(np.int32)
        ok = (ua > 0) & (ub > 0)
        u = np.stack([ua[ok], ub[ok]], 1)
        cnt = cnt[ok]
    else:
        u = np.zeros((0, 2), np.int32)
        cnt = np.zeros(0, np.int32)
    top1 = np.full(n + 1, -1, np.int32)
    top2 = np.full(n + 1, -1, np.int32)
    c1 = np.zeros(n + 1, np.int32)
    c2 = np.zeros(n + 1, np.int32)
    for (a, b), k in zip(u, cnt):
        a, b = int(a), int(b)
        if k > c1[a]:
            c2[a], top2[a], c1[a], top1[a] = c1[a], top1[a], k, b
        elif k > c2[a]:
            c2[a], top2[a] = k, b
        if k > c1[b]:
            c2[b], top2[b], c1[b], top1[b] = c1[b], top1[b], k, a
        elif k > c2[b]:
            c2[b], top2[b] = k, a

    # 4) 区域代表色（同色连通块，任取一个像素即可）转 OKLab
    lab = oklab(fill.astype(np.float32) / 255.0)
    present, first = np.unique(labels.ravel(), return_index=True)
    rep = np.zeros(n + 1, np.int32)
    rep[present] = first
    rlab = lab.reshape(-1, 3)[np.minimum(rep, h * w - 1)]

    stats = dict(cand=int(cand.sum()), no_two=0, not_between=0, too_close=0,
                 bad_t=0, bad_perp=0)
    target = np.arange(n + 1, dtype=np.int32)
    cleaned = 0
    changed_px = 0
    for si in np.flatnonzero(cand).tolist():
        i = si + 1
        a, b = int(top1[i]), int(top2[i])
        if a < 1 or b < 1:
            stats["no_two"] += 1
            continue
        # 两侧邻居必须占掉这条细带周长的 55% 以上，且次邻居至少 18%
        if (int(c1[i]) + int(c2[i])) / max(float(bcnt[i]), 1.0) < 0.55:
            stats["not_between"] += 1
            continue
        if int(c2[i]) < 0.18 * float(bcnt[i]):
            stats["not_between"] += 1
            continue
        la, lb, ls = rlab[a], rlab[b], rlab[i]
        v = lb - la
        d = float(np.linalg.norm(v))
        if d < 0.12:
            stats["too_close"] += 1
            continue
        t = float(np.dot(ls - la, v) / (d * d))
        if not (0.10 <= t <= 0.90):
            stats["bad_t"] += 1
            continue
        perp = float(np.linalg.norm(ls - (la + t * v)))
        if perp > 0.032:
            stats["bad_perp"] += 1
            continue
        tgt = a if t < 0.50 else b
        target[i] = tgt
        cleaned += 1
        changed_px += int(area[si])
    flat_fill = fill.reshape(-1, 3)
    dst_px = rep[target[labels]]
    out = flat_fill[np.minimum(dst_px, h * w - 1)].reshape(h, w, 3).astype(np.uint8)
    stats["seconds"] = round(time.time() - t0, 2)
    return out, cleaned, changed_px, stats


def report(name, fill):
    try:
        r = pc.check(fill)
        return "%-14s 色数=%3d 色块=%5d 碎块=%5d(%.0f%%) 细线区=%.1f%%" % (
            name, r.get("colors", 0), r.get("regions", 0), r.get("tiny_regions", 0),
            r.get("tiny_ratio", 0.0), r.get("thin_area_pct", 0.0))
    except Exception as e:
        return "%s: %s" % (name, e)


def make_compare(src_path, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    if os.environ.get("LEARN_SMALL"):
        lf.WORK_W = int(os.environ["LEARN_SMALL"])
    img = lf._load_rgb(src_path)
    work = img
    h, w = work.shape[:2]
    if w != lf.WORK_W:
        sc = lf.WORK_W / float(w)
        work = cv2.resize(work, (lf.WORK_W, max(1, int(round(h * sc)))),
                          interpolation=cv2.INTER_AREA if w > lf.WORK_W else cv2.INTER_LANCZOS4)
        if w < lf.WORK_W:
            work = lf.anchor_lab_tone(img, work)
    fill0, n_used = lf.posterize(work)
    fill0, ndw = lf.strip_isolated_bright(fill0)

    rows = [report("不处理", fill0)]
    base, e0, s0 = lf.smooth_color_edges(fill0)
    rows.append(report("v7.30 模糊法", base) + " 改像素=%d" % s0)
    strict, ncl, npx, stats = strict_aa_defringe(fill0)
    rows.append(report("v1.1 严格法", strict) + " 清理=%d 改像素=%d %s" % (ncl, npx, stats))
    hybrid, e1, s1 = lf.smooth_color_edges(strict)
    rows.append(report("严格+模糊", hybrid) + " 改像素=%d" % s1)

    name = os.path.splitext(os.path.basename(src_path))[0]
    for tag, arr in (("base", base), ("strict", strict), ("hybrid", hybrid)):
        Image.fromarray(arr).save(os.path.join(out_dir, "%s-%s.png" % (name, tag)))

    # 局部放大三栏图：取画面中部 360x360
    hh, ww = base.shape[:2]
    x0, y0 = max(0, ww // 2 - 180), max(0, hh // 2 - 180)
    box = (x0, y0, min(ww, x0 + 360), min(hh, y0 + 360))
    crops = [Image.fromarray(a).crop(box).resize((540, 540), Image.Resampling.NEAREST)
             for a in (base, strict, hybrid)]
    canvas = Image.new("RGB", (540 * 3 + 40, 600), (245, 245, 245))
    d = ImageDraw.Draw(canvas)
    for i, (tag, cr) in enumerate(zip(("v7.30 模糊顺滑", "v1.1 严格去毛边", "先严格后模糊"), crops)):
        canvas.paste(cr, (i * 560, 50))
        d.text((i * 560 + 10, 18), tag, fill=(20, 20, 20))
    cmp_path = os.path.join(out_dir, "对比-v1.1.0-去毛边-%s.png" % name)
    canvas.save(cmp_path)
    return name, rows, cmp_path


if __name__ == "__main__":
    srcs = [
        "C:/Users/ASUS/Desktop/转SVG/6da2f17e6df542ae864cc97fa08620ef.png",
        "C:/Users/ASUS/Desktop/转SVG/101.jpg",
    ]
    if len(sys.argv) > 1:
        srcs = sys.argv[1:]
    out = "F:/DSH-Work/workspace/img2svg/_dev/_learn_v1110"
    for s in srcs:
        if not os.path.isfile(s):
            print("skip missing", s, flush=True)
            continue
        print("start", s, flush=True)
        name, rows, cmp_path = make_compare(s, out)
        print("\n==== %s ====" % name, flush=True)
        for r in rows:
            print(r, flush=True)
        print("对比图:", cmp_path, flush=True)
