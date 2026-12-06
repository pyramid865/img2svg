# -*- coding: utf-8 -*-
"""碎块清理（色差条件版）：只把「面积小 且 与邻居颜色几乎一样」的碎块并进邻居。

为什么加色差条件（2026-12-01）：
  上一版 merge_small_islands 只按面积并，结果眼线的小碎片被并到皮肤上，眼睛被吃掉。
  正确的判据是两条同时成立才并：
     面积 < min_area（小）
     且 与邻居的 OKLab 色差 < dE（几乎看不出区别）
  这样皮肤上的花斑（色差极小）会被清干净，而瞳孔/睫毛/高光（色差大）一定留住。
"""
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "v8_truth"))


def _oklab_pal(pal_rgb):
    from quant_svg import _srgb_to_oklab
    return _srgb_to_oklab(np.asarray(pal_rgb, np.float32) / 255.0)


def merge_by_color(lab, pal_rgb, min_area=40, dE=0.06, progress=None):
    """面积小 + 色差小 的连通块并进最相近的邻居色。返回 (新 lab, 改动像素数)。"""
    from scipy import ndimage
    h, w = lab.shape
    n_lab = int(lab.max()) + 1
    ok = _oklab_pal(pal_rgb)
    todo = np.zeros((h, w), bool)
    for ci in range(n_lab):
        mask = (lab == ci).astype(np.uint8)
        if not mask.any():
            continue
        n, cc, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
        if n <= 1:
            continue
        small = [k for k in range(1, n) if stats[k, cv2.CC_STAT_AREA] < min_area]
        if not small:
            continue
        # 每个小块的邻居色：把小块膨胀一圈，取环上的 label
        for k in small:
            comp = (cc == k)
            x, y, bw, bh = stats[k, cv2.CC_STAT_LEFT], stats[k, cv2.CC_STAT_TOP], \
                stats[k, cv2.CC_STAT_WIDTH], stats[k, cv2.CC_STAT_HEIGHT]
            y0, y1 = max(0, y - 2), min(h, y + bh + 2)
            x0, x1 = max(0, x - 2), min(w, x + bw + 2)
            sub = comp[y0:y1, x0:x1]
            ring = cv2.dilate(sub.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
            ring &= ~sub
            nb = lab[y0:y1, x0:x1][ring]
            if nb.size == 0:
                continue
            vals, counts = np.unique(nb, return_counts=True)
            vals = vals[vals != ci]
            if vals.size == 0:
                continue
            d = np.linalg.norm(ok[vals] - ok[ci], axis=1)
            j = int(np.argmin(d))
            if d[j] < dE:
                todo[y0:y1, x0:x1] |= sub
    if not todo.any():
        return lab, 0
    ind = ndimage.distance_transform_edt(todo, return_distances=False, return_indices=True)
    out = lab.copy()
    out[todo] = out[tuple(ind[:, todo])]
    if progress:
        progress("碎块清理：%d 像素" % int(todo.sum()))
    return out, int(todo.sum())
