# -*- coding: utf-8 -*-
"""按「可测量的画面结构」分配颜色预算（自研，不依赖任何模型）。

为什么放弃语义部位
------------------
最初想照竞品 `semantic_parts.py` 的思路按「头发/脸/衣服/背景」给预算。
实测在真实素材上此路不通：一张动漫街景里，土黄墙面、暖色石板路的色相
和皮肤几乎重合，纯阈值把半张背景判成皮肤（2048×1550 一张图，11 个肤色块
里只有 2 个是真的）。竞品能这么做，是因为它有 17 MB 的 8 类分割模型；
我们没有也不该为这件事塞模型。

换成可以稳定量出来的东西
------------------------
不判断「这是什么」，只判断「这里值不值得多给颜色」：

``BORDER_BG``  贴着画面边缘的大块 —— 天空、墙、地面这类铺底区域，
               多一个色阶几乎看不出来，合并放宽（省换料次数）；
``LARGE_FLAT`` 面积很大且内部边缘稀疏的块 —— 大片平涂，
               内部没有信息，合并放宽；
``DENSE``      边缘密度高的块 —— 五官、发丝、文字、细节区，
               合并收紧（保住层次）；
``NORMAL``     其余。

这四类全部由几何/统计量决定，换任何图都不会误判成另一类，代价是它不懂语义
（比如无法区分「脸的皮肤」和「土黄墙面」）——但这两者的**预算需求本来相同**：
都是大面积平涂，都该让档位而不是硬留色带。

只用 numpy + cv2，与 linefirst 同一套依赖。
"""
from __future__ import annotations

import cv2
import numpy as np

PART_BORDER_BG = 0
PART_LARGE_FLAT = 1
PART_DENSE = 2
PART_NORMAL = 3

PART_NAMES = {
    PART_BORDER_BG: "铺底大块",
    PART_LARGE_FLAT: "平坦大块",
    PART_DENSE: "细节区",
    PART_NORMAL: "普通",
}

# 合并容忍度倍率：>1 更容易合并（省档），<1 更难合并（保层次）
PART_MERGE_GAIN = {
    PART_BORDER_BG: 1.55,
    PART_LARGE_FLAT: 1.30,
    PART_DENSE: 0.45,
    PART_NORMAL: 1.00,
}

# 判定阈值（都能从图里量出来，不依赖素材类型）
BORDER_BAND_FRAC = 0.02      # 边框窄带取短边的 2%
BORDER_HIT_MIN = 0.10        # 某色号占边框窄带 10% 以上 → 铺底
LARGE_AREA_FRAC = 0.055      # 单块面积超过全图 5.5% → 大块
FLAT_EDGE_MAX = 0.14         # 大块内部边缘像素占比低于 14% → 算平坦
DENSE_EDGE_MIN = 0.26        # 边缘占比高于 26% → 细节区


def _edge_density(rgb: np.ndarray, region_mask: np.ndarray) -> float:
    """某块内部的边缘像素占比（Sobel 幅度阈值，与 linefirst 同口径）。"""
    if not region_mask.any():
        return 0.0
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).astype(np.float32)
    gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
    mag = np.hypot(gx, gy)
    # 用整图的强边阈值，保证跨图可比
    thr = max(40.0, float(np.percentile(mag, 88)))
    return float((mag[region_mask] > thr).mean())


def segment(rgb: np.ndarray, labels: np.ndarray, min_region_px: int = 64) -> tuple:
    """给每个色号分配一个预算类别。

    参数
    ----
    rgb           : (H, W, 3) uint8，和 labels 对齐
    labels        : (H, W) int32，色号图（-1 为空）
    min_region_px : 太小的块一律算「细节区」判定的候选，不参与大块判定

    返回
    ----
    (part, stats)：``part[region_id]`` 是 PART_* 之一
    """
    h, w = labels.shape
    vis = labels >= 0
    if not vis.any():
        return np.zeros(1, np.int8), {"regions": 0}

    n = int(labels.max()) + 1
    flat = labels.ravel()
    area = np.bincount(flat[vis.ravel()], minlength=n).astype(np.float64)
    total_area = max(float(area.sum()), 1.0)
    part = np.full(n, PART_NORMAL, dtype=np.int8)

    # --- 1) 铺底大块：占住画面边框窄带 --------------------------------
    band = max(1, int(round(min(h, w) * BORDER_BAND_FRAC)))
    strip = np.concatenate([
        labels[:band, :].ravel(), labels[-band:, :].ravel(),
        labels[:, :band].ravel(), labels[:, -band:].ravel(),
    ])
    strip = strip[strip >= 0]
    if strip.size:
        hit = np.bincount(strip, minlength=n).astype(np.float64)
        frac = hit / float(strip.size)
        # 同时要求它确实有点体量，避免细碎边框装饰被当成背景
        part[(frac >= BORDER_HIT_MIN) & (area >= total_area * 0.004)] = PART_BORDER_BG

    # --- 2) 大面积平坦块：面积大 + 内部边缘稀疏 -----------------------
    big_ids = np.flatnonzero((area >= total_area * LARGE_AREA_FRAC)
                             & (part == PART_NORMAL))
    for rid in big_ids.tolist():
        m = (labels == rid)
        if _edge_density(rgb, m) <= FLAT_EDGE_MAX:
            part[rid] = PART_LARGE_FLAT

    # --- 3) 细节区：边缘密度高 ----------------------------------------
    # 只在面积不太大的块上判定（超大块哪怕有边也是平涂为主，别整体收紧）
    cand = np.flatnonzero((area >= min_region_px)
                          & (area <= total_area * LARGE_AREA_FRAC)
                          & (part == PART_NORMAL))
    for rid in cand.tolist()[:600]:          # 上限防极端图拖慢
        m = (labels == rid)
        if _edge_density(rgb, m) >= DENSE_EDGE_MIN:
            part[rid] = PART_DENSE

    stats = {"regions": n}
    for pid, pname in PART_NAMES.items():
        m = part == pid
        stats[pname] = int(m.sum())
    return part, stats


def merge_gain(part: np.ndarray) -> np.ndarray:
    """每个色号的合并容忍度倍率。"""
    gain = np.ones(len(part), np.float32)
    for pid, g in PART_MERGE_GAIN.items():
        gain[part == pid] = g
    return gain
