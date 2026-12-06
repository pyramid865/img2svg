# -*- coding: utf-8 -*-
"""阶段 B 消融实验：逐段关掉分色管线的清理步骤，看哪一步在吞细结构。

只读地调用 linefirst 的内部函数，不改主程序。
输出：每种配置的连通色块数、小碎块占比、色差。
"""
import os
import sys
import time

sys.path.insert(0, r"F:/DSH-Work/workspace/img2svg")
import cv2
import numpy as np
import linefirst as lf


def posterize_cfg(rgb, bands, detail, vote, blur, speck, merge, median, edge_thr):
    h, w = rgb.shape[:2]
    lab_w = lf._oklab_w(rgb)
    edges = lf._edge_strength(lab_w, (h, w)) > edge_thr
    cen = lf._fit_palette(lab_w, bands)
    if detail and edges.any():
        cd = lf._fit_palette(lab_w, detail, mask=edges)
        if cd is not None:
            cen = np.concatenate([cen, cd], 0)
    raw = lf._assign(lab_w, cen).reshape(h, w)
    low = ~edges
    if blur > 0 and low.any():
        smooth_rgb = lf._adaptive_blur(rgb, low, blur)
        smooth = lf._assign(lf._oklab_w(smooth_rgb), cen).reshape(h, w)
        base = np.where(low, smooth, raw)
        labels = np.where(low, lf._soft_vote(base, vote, low), raw) if vote > 0 else base
    else:
        labels = lf._soft_vote(raw, vote) if vote > 0 else raw.copy()
    if speck > 0:
        labels = lf._merge_specks(labels, lab_w, speck, lf.SPECK_KEEP_DE)
    if merge > 0:
        labels = lf._merge_close_classes(labels, lab_w, merge, lf.MERGE_SPAN)
    if median > 0:
        u8 = labels.astype(np.uint8)
        for _ in range(median):
            u8 = cv2.medianBlur(u8, 3)
        labels = u8.astype(labels.dtype)
    return labels


def stats(labels, rgb, lab_w):
    reg, n = lf._label_by_value(labels)
    sizes = np.bincount(reg.ravel(), minlength=n + 1)[1:]
    if not len(sizes):
        return {}
    n_cls = int(labels.max()) + 1
    # 抽样色差：用中位数当每档颜色
    cnt = np.bincount(labels.ravel(), minlength=n_cls).astype(np.float64)
    pal = np.stack([np.bincount(labels.ravel(), lab_w[:, i], minlength=n_cls)
                    for i in range(3)], 1) / np.maximum(cnt, 1)[:, None]
    rng = np.random.default_rng(7)
    idx = rng.choice(labels.size, min(30000, labels.size), replace=False)
    d = np.linalg.norm(lab_w[idx] - pal[labels.ravel()[idx]], axis=1)
    return {
        "regions": int(n),
        "classes": int(n_cls),
        "small48": int((sizes < 48).sum()),
        "small4": int((sizes < 4).sum()),
        "median_size": float(np.median(sizes)),
        "mean_de": float(d.mean()),
    }


CFG = [
    ("基线 v7.33",       dict(vote=3.0, blur=4.0, speck=48, merge=0.040, median=3)),
    ("关中值滤波",       dict(vote=3.0, blur=4.0, speck=48, merge=0.040, median=0)),
    ("关碎块合并",       dict(vote=3.0, blur=4.0, speck=0,  merge=0.040, median=3)),
    ("关近色合并",       dict(vote=3.0, blur=4.0, speck=48, merge=0,     median=3)),
    ("投票减弱 3→1",     dict(vote=1.0, blur=4.0, speck=48, merge=0.040, median=3)),
    ("关开阔区模糊",     dict(vote=3.0, blur=0.0, speck=48, merge=0.040, median=3)),
    ("弱化 votes+blur", dict(vote=1.0, blur=1.0, speck=16, merge=0.020, median=1)),
    ("全关（裸量化）",   dict(vote=0.0, blur=0.0, speck=0,  merge=0,     median=0)),
]


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("image")
    ap.add_argument("--bands", type=int, default=56)
    ap.add_argument("--detail", type=int, default=18)
    args = ap.parse_args()
    rgb = lf._load_rgb(args.image)
    lab_w = lf._oklab_w(rgb)
    print(f"图像 {args.image} 尺寸 {rgb.shape[1]}x{rgb.shape[0]} 档数 {args.bands}+{args.detail}")
    print(f"{'配置':<18}{'连通块':>9}{'色档':>7}{'<48px':>9}{'<4px':>8}{'中位块':>8}{'色差':>8}{'秒':>7}")
    for name, cfg in CFG:
        t = time.time()
        labels = posterize_cfg(rgb, args.bands, args.detail,
                               cfg["vote"], cfg["blur"], cfg["speck"],
                               cfg["merge"], cfg["median"], lf.EDGE_THR)
        s = stats(labels, rgb, lab_w)
        print(f"{name:<18}{s['regions']:>9}{s['classes']:>7}{s['small48']:>9}"
              f"{s['small4']:>8}{s['median_size']:>8.1f}{s['mean_de']:>8.3f}{time.time()-t:>7.1f}")


if __name__ == "__main__":
    main()
