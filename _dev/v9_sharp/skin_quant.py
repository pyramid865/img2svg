# -*- coding: utf-8 -*-
"""分区限色：给「皮肤」单独留一份色档，解决两个老毛病。

为什么需要（2026-12-01 反复实测）：
  全局 k-means 按像素数量分配色档。背景白占了巨大面积，白色档的中心就压在近白处，
  淡粉肤色（明度接近白、饱和很低）被吸到白色档 → 脸上出现白斑。
    · 把明度权重调小（cb 0.2）能压住发白，但明暗层次一起丢，脸变平。
    · 平滑狠一点（sigmaColor 45）能压住白斑，但腮红/阴影被抹掉。
    · 误差补偿、面积平均分配都试过，治不了根。
  根因是「肤色分不到档」，所以把皮肤单独拿出来聚类：皮肤 22% 的色档、其余 78%，
  两边的色档互不抢占，白斑和腮红就能同时成立。

皮肤判据用 YCrCb 范围（对光照比 RGB 稳定），再叠一次形态学闭运算填掉小洞。
"""
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "v8_truth"))
import quant_svg


def skin_mask(bgr):
    """返回 bool 掩膜：True = 皮肤。"""
    ycc = cv2.cvtColor(bgr, cv2.COLOR_BGR2YCrCb)
    _, cr, cb = cv2.split(ycc)
    m = ((cr > 137) & (cr < 178) & (cb > 82) & (cb < 132)).astype(np.uint8)
    k = np.ones((5, 5), np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, k, iterations=2)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, k, iterations=1)
    return m.astype(bool)


def quantize_two_zone(bgr, total=160, skin_share=0.22, chroma_boost=0.2, sample=0.35):
    """皮肤与其余部分分开聚类。返回 (label 图, 色板 RGB Nx3)。"""
    h, w = bgr.shape[:2]
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
    lab = quant_svg._srgb_to_oklab(rgb)
    m = skin_mask(bgr)
    if m.sum() < 500:                     # 没有皮肤（风景图等）就走单区
        m[:] = False
    n_skin = max(8, int(round(total * skin_share))) if m.any() else 0
    n_other = max(8, total - n_skin)

    def build(mask_pick, k):
        small = cv2.resize(lab, (max(1, int(w * sample)), max(1, int(h * sample))),
                           interpolation=cv2.INTER_AREA)
        sm = cv2.resize(mask_pick.astype(np.uint8), (small.shape[1], small.shape[0]),
                        interpolation=cv2.INTER_NEAREST).astype(bool)
        src = small[sm] if sm.any() else small.reshape(-1, 3)
        return quant_svg.build_palette(src.reshape(-1, 3), k, seed=0,
                                       chroma_boost=chroma_boost)

    cents_skin = build(m, n_skin) if n_skin else None
    cents_other = build(~m, n_other) if m.any() else build(np.zeros((h, w), bool), total)

    idx = np.zeros((h, w), np.int32)
    pal_parts = []
    off = 0
    if cents_skin is not None:
        sub = lab[m].reshape(-1, 1, 3)
        i, _ = quant_svg.assign(sub, cents_skin, chroma_boost=chroma_boost)
        idx[m] = np.asarray(i).reshape(-1) + off
        pal_parts.append(quant_svg._oklab_to_srgb_uint8(cents_skin.reshape(-1, 1, 3)).reshape(-1, 3))
        off += len(cents_skin)
    notm = ~m
    if notm.any():
        sub = lab[notm].reshape(-1, 1, 3)
        i, _ = quant_svg.assign(sub, cents_other, chroma_boost=chroma_boost)
        idx[notm] = np.asarray(i).reshape(-1) + off
        pal_parts.append(quant_svg._oklab_to_srgb_uint8(cents_other.reshape(-1, 1, 3)).reshape(-1, 3))
    pal = np.concatenate(pal_parts, axis=0)
    return idx, pal
