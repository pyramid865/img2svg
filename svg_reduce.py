# -*- coding: utf-8 -*-
"""SVG 层面降色：拿 v9 全色描摹结果，把 fill 颜色合并到目标色数，几何一点不动。

为什么这么做（本次教训）：
  「先限色再描摹」会让描摹工具(vtracer)重新调色、把淡粉肤色吃成白色，或在边界造疙瘩。
  正确做法是先全色描好（几何/颜色都对），再只在 SVG 里把相近 fill 合并——路径不动，
  只改 fill 的颜色值，因此绝不会发白、不会出疙瘩。

合并策略：
  - 用每个 fill 的「总面积」做权重，在 OKLab 里做加权 k-means 到 k 个色。
  - 面积大的主色（皮肤、衣服、背景）优先保住。
  - 每个原 fill 映射到最近的新色。
"""
import argparse
import os
import re
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def _srgb_to_oklab(rgb):
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    l = 0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b
    m = 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b
    s = 0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b
    l_, m_, s_ = np.cbrt(l), np.cbrt(m), np.cbrt(s)
    L = 0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_
    A = 1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_
    B = 0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_
    return np.stack([L, A, B], axis=-1).astype(np.float32)


def _oklab_to_srgb(lab):
    L, A, B = lab[..., 0], lab[..., 1], lab[..., 2]
    l_ = L + 0.3963377774 * A + 0.2158037573 * B
    m_ = L - 0.1055613458 * A - 0.0638541728 * B
    s_ = L - 0.0894841775 * A - 1.2914855480 * B
    l, m, s = l_ ** 3, m_ ** 3, s_ ** 3
    r = 4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s
    g = -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s
    b = -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s
    return np.clip(np.stack([r, g, b], axis=-1), 0, 1)


def _hex2rgb(h):
    h = h.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return [int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]


def _path_area(d):
    """粗略面积：用坐标点包围盒 + 点数估计（不必精确，只用于加权）。"""
    nums = re.findall(r"-?\d+\.?\d*", d)
    if len(nums) < 6:
        return 1.0
    xs = [float(x) for x in nums[0::2]]
    ys = [float(x) for x in nums[1::2]]
    if not xs or not ys:
        return 1.0
    w = max(xs) - min(xs)
    h = max(ys) - min(ys)
    return max(1.0, w * h)


def reduce_svg(src, dst, k=160, chroma_boost=0.6, protect_small=0.0):
    """把 src 的 fill 合并到 k 色，写 dst。返回统计。"""
    t0 = time.time()
    txt = open(src, encoding="utf-8", errors="ignore").read()
    # 解析每个 path 的 fill 与面积
    fills, weights = [], []
    for m in re.finditer(r'<path\b[^>]*\bfill="(#[0-9a-fA-F]{3,6})"[^>]*\bd="([^"]*)"', txt):
        fills.append(m.group(1).lower())
        weights.append(_path_area(m.group(2)))
    # 有的 path d 在 fill 之前，补一遍
    if not fills:
        for m in re.finditer(r'd="([^"]*)"[^>]*fill="(#[0-9a-fA-F]{3,6})"', txt):
            fills.append(m.group(2).lower())
            weights.append(_path_area(m.group(1)))
    if not fills:
        raise RuntimeError("没找到 fill 属性")

    uniq = sorted(set(fills))
    idx = {c: i for i, c in enumerate(uniq)}
    w = np.zeros(len(uniq), np.float64)
    for c, wt in zip(fills, weights):
        w[idx[c]] += wt
    rgb = np.array([_hex2rgb(c) for c in uniq], np.float32)
    lab = _srgb_to_oklab(rgb)

    # 加权 k-means
    from scipy.cluster.vq import kmeans2
    # 权重转成采样概率，重复采样近似加权
    p = w / w.sum()
    rng = np.random.RandomState(0)
    take = min(200000, max(2000, len(uniq) * 200))
    sidx = rng.choice(len(uniq), take, replace=True, p=p)
    sample = lab[sidx].copy()
    sample[:, 0] *= chroma_boost
    kk = min(k, len(uniq))
    cent, _ = kmeans2(sample, kk, minit="++", iter=30, seed=0)
    cent[:, 0] /= chroma_boost

    # 每个原色映射到最近中心
    lab_s = lab.copy(); lab_s[:, 0] *= chroma_boost
    cents = cent.copy(); cents[:, 0] *= chroma_boost
    d2 = (lab_s ** 2).sum(1)[:, None] - 2 * lab_s @ cents.T + (cents ** 2).sum(1)[None, :]
    assign = d2.argmin(1)

    # 生成映射表
    mapping = {}
    for i, c in enumerate(uniq):
        r, g, b = (_oklab_to_srgb(cent[assign[i]]) * 255 + 0.5).astype(int)
        mapping[c] = "#%02x%02x%02x" % (int(r), int(g), int(b))

    def repl(m):
        return 'fill="%s"' % mapping.get(m.group(1).lower(), m.group(1))

    txt2 = re.sub(r'fill="(#[0-9a-fA-F]{3,6})"', repl, txt)
    open(dst, "w", encoding="utf-8", newline="\n").write(txt2)
    used = len(set(mapping.values()))
    return dict(orig_colors=len(uniq), new_colors=used, target=k,
                bytes=os.path.getsize(dst), seconds=round(time.time() - t0, 1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--colors", type=int, default=160)
    ap.add_argument("--chroma-boost", type=float, default=0.6)
    a = ap.parse_args()
    r = reduce_svg(a.src, a.dst, a.colors, a.chroma_boost)
    print("原色数=%d → 新色数=%d (目标%d) 大小=%.2fMB 耗时=%.1fs"
          % (r["orig_colors"], r["new_colors"], r["target"],
             r["bytes"] / 1048576.0, r["seconds"]))


if __name__ == "__main__":
    main()
