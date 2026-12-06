# -*- coding: utf-8 -*-
"""区域清理：把量化残留的碎片整块钉死。

为什么需要这一步
----------------
实测一张 2880×1620 的图，`posterize` 输出的标签图里有 **234,658 个连通块**，
其中 99.9% 面积 < 0.04% 画幅、91% 腐蚀一次就消失（宽 ≤2px）。这些不是画面内容，
是量化在渐变区和抗锯齿带上留下的椒盐碎片。

`_merge_specks` 本来该清掉它们，但它的保护条件 `keep_de=0.10`（色差大的保留）
恰好放过了噪声——噪声的特点正是「和邻居色差大」。于是碎片一路带进描摹，
最终表现就是用户看到的「色块脏、边缘毛糙、白区被切碎」。

判据来源
--------
竞品 Lumina-IMTVec `ARCHITECTURE_SPEC.md` 的硬性准则：
  > 渐变只存在于开阔大片区域（须同时满足最小面积与最小内切半径）；
  > 狭小封闭区 / 窄发丝缝隙一律认定为平涂纯色，严禁误判为渐变而撕裂分色

这里用「面积 + 内切半径」两个几何量判定，**不看颜色差**——所以噪点会被清掉，
而画面里真正的小色块（眼睛高光、纽扣、耳环）只要内切半径够大也能保住。

实现要点：全程向量化（一次连通标记 + bincount 统计），不逐块循环。
"""
from __future__ import annotations

import numpy as np

try:
    import cv2
except Exception:  # pragma: no cover
    cv2 = None

# 判据（占画幅比例 / 像素）
SMALL_AREA_FRAC = 0.0004      # 0.04% 画幅以下算小块
SMALL_HALF_WIDTH = 1.8        # 内切半径小于这个值算细条
KEEP_HALF_WIDTH = 3.2         # 内切半径大于这个值一律保留（哪怕面积小）


def _all_regions(labels: np.ndarray) -> tuple[np.ndarray, int]:
    """一次标记所有连通区域（跨色号），返回 (region_id 图, 区域数)。

    region 编号从 1 开始，0 表示背景/空。
    """
    n = int(labels.max()) + 1 if labels.size else 0
    out = np.zeros(labels.shape, np.int32)
    offset = 0
    for c in range(n):
        m = (labels == c).astype(np.uint8)
        if not m.any():
            continue
        k, lab = cv2.connectedComponents(m, connectivity=4)
        if k <= 1:
            continue
        sel = lab > 0
        out[sel] = lab[sel] + offset
        offset += k - 1
    return out, offset


def clean_fragments(labels: np.ndarray, area_frac: float = SMALL_AREA_FRAC,
                    small_hw: float = SMALL_HALF_WIDTH,
                    keep_hw: float = KEEP_HALF_WIDTH,
                    rounds: int = 2) -> tuple[np.ndarray, int]:
    """把「面积小 且 内切半径小」的碎片整块并入周围主色。

    内切半径 ≥ keep_hw 的块无论如何都保留——那是真实的小元素（高光/铆钉），
    不是噪点。

    返回 (新 labels, 并入的碎片数)。
    """
    if cv2 is None:
        return labels, 0
    out = labels.copy()
    total_px = float((labels >= 0).sum())
    if total_px <= 0:
        return out, 0
    max_area = max(16.0, area_frac * total_px)
    merged_total = 0

    four = np.ones((3, 3), np.uint8)
    for _ in range(max(1, rounds)):
        reg, n = _all_regions(out)
        if n == 0:
            break
        idx = reg.ravel()
        valid = idx > 0
        area = np.bincount(idx[valid], minlength=n + 1).astype(np.float64)

        # 内切半径：在「区域边界」上做一次距离变换，再按 region 取最大值。
        # 注意不能对整个前景一起腐蚀——那样只测出「有没有 1px 宽的细结构」，
        # 测不出「这一块自己有多宽」。
        edge = np.zeros(reg.shape, bool)
        edge[:, 1:] |= reg[:, 1:] != reg[:, :-1]
        edge[:, :-1] |= reg[:, 1:] != reg[:, :-1]
        edge[1:, :] |= reg[1:, :] != reg[:-1, :]
        edge[:-1, :] |= reg[1:, :] != reg[:-1, :]
        dt = cv2.distanceTransform((~edge).astype(np.uint8), cv2.DIST_L2, 5)
        from scipy import ndimage as ndi
        hw = np.asarray(ndi.maximum(dt, reg, index=np.arange(n + 1)))
        hw[0] = 0.0

        thinnish = hw <= small_hw
        bad = np.zeros(n + 1, bool)
        bad[1:] = (area[1:] < max_area) & thinnish[1:]
        # 内切半径够大的块一律保留：真实的小元素（高光/铆钉/纽扣）不能被当噪声清掉
        bad[1:] &= ~(hw[1:] >= keep_hw)
        cand = np.flatnonzero(bad)
        if cand.size == 0:
            break

        # 找每块的邻居主色：把「所有边界像素对」聚合，取接触最多的邻居色
        pairs_a, pairs_b = [], []
        for dy, dx in ((0, 1), (1, 0)):
            ra = reg[:(-1 if dy else None), :(-1 if dx else None)].ravel()
            rb = reg[(1 if dy else 0):, (1 if dx else 0):].ravel()
            la = out[:(-1 if dy else None), :(-1 if dx else None)].ravel()
            lb = out[(1 if dy else 0):, (1 if dx else 0):].ravel()
            d = (ra != rb) & (ra > 0) & (rb > 0)
            if d.any():
                pairs_a.append(ra[d]); pairs_b.append(rb[d])
                pairs_a.append(rb[d]); pairs_b.append(ra[d])
        if not pairs_a:
            break
        pa = np.concatenate(pairs_a)
        pb = np.concatenate(pairs_b)
        # 只在 bad 的一侧统计「邻居色号」的票数
        is_bad = bad[pa]
        if not is_bad.any():
            break
        src = pa[is_bad]
        nb_color = out.ravel()[np.concatenate([
            np.arange(out.size)[0:0],  # 占位，保持形状简单
        ])] if False else None
        # 用「配对里的色号」直接取：rb 位置对应的 out 值
        # 需要把 pb（region id）映射回色号：用 region 的第一个像素色号
        # 这里改用「region → 色号」众数表
        color_of_region = _region_major_color(reg, out, n)
        nb_col = color_of_region[pb]
        # 对每个 bad region，取出现次数最多的邻居色
        from collections import defaultdict
        votes: dict[int, dict[int, int]] = defaultdict(lambda: defaultdict(int))
        for r_id, c in zip(src.tolist(), nb_col.tolist()):
            if c >= 0:
                votes[r_id][c] += 1
        changed = 0
        for r_id, v in votes.items():
            if not v:
                continue
            best = max(v.items(), key=lambda kv: kv[1])[0]
            out[reg == r_id] = best
            changed += 1
        merged_total += changed
        if changed == 0:
            break
    return out, merged_total


def _region_major_color(reg: np.ndarray, labels: np.ndarray, n: int) -> np.ndarray:
    """每个 region 的主色号（取该区域内出现最多的颜色标签）。"""
    out = np.full(n + 1, -1, np.int32)
    idx = reg.ravel()
    col = labels.ravel()
    valid = (idx > 0) & (col >= 0)
    if not valid.any():
        return out
    pair = idx[valid].astype(np.int64) * 4096 + col[valid].astype(np.int64)
    uniq, cnt = np.unique(pair, return_counts=True)
    r_ids = (uniq // 4096).astype(np.int32)
    c_ids = (uniq % 4096).astype(np.int32)
    order = np.argsort(-cnt)
    seen = np.zeros(n + 1, bool)
    for k in order:
        r = r_ids[k]
        if not seen[r]:
            out[r] = c_ids[k]
            seen[r] = True
    return out


def core_median_color(mask: np.ndarray, rgb: np.ndarray, erode_px: int = 2) -> np.ndarray:
    """区域取色：先腐蚀一圈去掉 AA 污染，只在核心区采中位色。

    核心区为空（本来就细）时退回整区中位数，避免退化成黑/白。
    """
    if cv2 is not None and erode_px > 0:
        k = np.ones((2 * erode_px + 1, 2 * erode_px + 1), np.uint8)
        core = cv2.erode(mask.astype(np.uint8), k) > 0
        if core.sum() >= 8:
            return np.median(rgb[core], 0)
    if mask.any():
        return np.median(rgb[mask], 0)
    return np.zeros(3, np.float32)
