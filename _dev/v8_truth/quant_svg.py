# -*- coding: utf-8 -*-
"""逐像素限色原型：把颜色收拢到固定色板（不模糊、不合并位置），再描摹。

设计要点（针对 v8 失败教训）：
  - 绝不做空间模糊 / 碎块合并 —— 那会毁掉五官。
  - 只做「逐像素颜色归类」：每个像素独立地找色板里最接近的一档，几何位置完全不动。
  - 色板用 OKLab 空间的 k-means（感知均匀，比 RGB 更贴人眼），色板大小可控。
  - 归类后再交给 vtracer 描摹，因为图里只剩 N 种颜色，描出来就约 N 色。

CLI:
  python quant_svg.py 输入图 输出.svg --colors 128 [--sample-scale 0.5] [--speckle 4]
"""
import argparse
import os
import sys
import time

import numpy as np
import cv2

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def _read_bgr(path):
    data = np.fromfile(path, dtype=np.uint8)
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


def _srgb_to_oklab(rgb):
    """rgb float32 [0,1] HxWx3 -> oklab HxWx3（与 linefirst 同口径，用于感知距离）。"""
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    l = 0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b
    m = 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b
    s = 0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b
    l_ = np.cbrt(l)
    m_ = np.cbrt(m)
    s_ = np.cbrt(s)
    L = 0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_
    A = 1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_
    B = 0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_
    return np.stack([L, A, B], axis=-1).astype(np.float32)


def _lab_scaled(lab, chroma_boost):
    """把明度缩小、色度放大，让「色相不同但明暗相近」的颜色（如淡粉 vs 白）更容易被区分。

    chroma_boost 越小，越重视色相差异、越不看重明暗差异。
    """
    out = lab.copy()
    out[..., 0] *= chroma_boost
    return out


def build_palette(lab_pixels, k, seed=0, weights=None, chroma_boost=1.0):
    """OKLab 像素上做 k-means，返回 k 个中心（OKLab）。

    weights：每个像素的「重要度」。给了就按重要度加权采样——细节多的地方
    （人物、脸、发丝）多分颜色档，平涂背景（舞台、天空）少分，避免浅肤色被白色吃掉。
    chroma_boost：明度权重。越小越重视色相差异（救淡粉肤色不被归成白）。
    """
    from scipy.cluster.vq import kmeans2
    data = _lab_scaled(lab_pixels.reshape(-1, 3).astype(np.float32), chroma_boost)
    n = data.shape[0]
    rng = np.random.RandomState(seed)
    if weights is not None:
        w = weights.reshape(-1).astype(np.float64)
        if w.shape[0] != n:
            w = np.ones(n, np.float64)
        w = w / w.sum()
        take = min(n, 200000)
        idx = rng.choice(n, take, replace=True, p=w)
        sample = data[idx]
        sw = None
    else:
        if n > 200000:
            idx = rng.choice(n, 200000, replace=False)
            sample = data[idx]
        else:
            sample = data
        sw = None
    # 加权 k-means：用 kmeans2 的标准实现，权重通过重复采样近似（更稳）
    best_c, best_d = None, None
    for s in range(1):
        cent, _ = kmeans2(sample, k, minit="++", iter=25, seed=seed + s)
        d = ((sample[:, None, :] - cent[None, :, :]) ** 2).sum(-1).min(1)
        if sw is not None:
            d = float((d * sw).sum() / sw.sum())
        else:
            d = float(d.mean())
        if best_d is None or d < best_d:
            best_c, best_d = cent, d
    best_c = best_c.astype(np.float32).copy()
    best_c[:, 0] /= chroma_boost  # 明度还原回正常 OKLab
    return best_c


def assign(lab, centers, chroma_boost=1.0):
    """每个像素归到最近的中心，返回索引图与量化后的 OKLab。

    距离在「缩放空间」里算（像素和中心都按 chroma_boost 缩放 L），颜色值仍取正常空间中心。
    """
    h, w, _ = lab.shape
    flat = _lab_scaled(lab.reshape(-1, 3), chroma_boost)
    cs = centers.copy()
    cs[:, 0] *= chroma_boost
    out = np.empty(flat.shape[0], np.int32)
    CH = 200000
    c2 = (cs ** 2).sum(1)
    for i in range(0, flat.shape[0], CH):
        seg = flat[i:i + CH]
        d = (seg ** 2).sum(1)[:, None] - 2 * seg @ cs.T + c2[None, :]
        out[i:i + CH] = d.argmin(1)
    return out.reshape(h, w), centers[out].reshape(h, w, 3)


def _oklab_to_srgb_uint8(lab):
    """OKLab -> sRGB uint8（逆变换）。"""
    L, A, B = lab[..., 0], lab[..., 1], lab[..., 2]
    l_ = L + 0.3963377774 * A + 0.2158037573 * B
    m_ = L - 0.1055613458 * A - 0.0638541728 * B
    s_ = L - 0.0894841775 * A - 1.2914855480 * B
    l = l_ ** 3
    m = m_ ** 3
    s = s_ ** 3
    r = 4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s
    g = -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s
    b = -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s
    rgb = np.stack([r, g, b], axis=-1)
    rgb = np.clip(rgb, 0, 1)
    return (rgb * 255 + 0.5).astype(np.uint8)


def _detail_weights(img_bgr, sample_scale):
    """算「细节重要度」：梯度越强的地方权重越高（人物、脸、发丝），平涂区权重低。

    这样色板 k-means 会优先把颜色档给细节多的区域，浅肤色不再被背景白色挤掉。
    """
    g = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY).astype(np.float32)
    if sample_scale < 1.0:
        h, w = g.shape
        g = cv2.resize(g, (max(1, int(w * sample_scale)), max(1, int(h * sample_scale))),
                       interpolation=cv2.INTER_AREA)
    gx = cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3)
    mag = np.hypot(gx, gy)
    # 归一化后加底数 1，保证平涂区也有基础采样概率（不至于完全没颜色）
    mag = mag / (np.percentile(mag, 99) + 1e-6)
    w = 1.0 + 3.0 * np.clip(mag, 0, 1.0)
    return w.astype(np.float32)


def quantize(img_bgr, n_colors, sample_scale=0.5, seed=0, return_palette=False,
             prefilter=0, detail_weight=True, chroma_boost=0.5):
    """逐像素限色，返回 (量化后BGR图, 实际色数[, 色板RGB])。

    prefilter：量化前做「保边去噪」的双边滤波直径。调大→去掉更多 1px 噪点、体积更小，
      但过大会略微软化细节。0=不做。它只清杂色不动几何结构。
    detail_weight：给细节区加权分配色板。关掉则平均分配（旧行为）。
    chroma_boost：明度权重，默认 0.5（更重视色相）。调小→更保肤色色相、但可能加重色块；
      调大→更贴明暗、但浅色可能被白吃掉。
    """
    work = img_bgr
    if prefilter and prefilter > 0:
        work = cv2.bilateralFilter(img_bgr, prefilter, 28, 8)
    rgb = cv2.cvtColor(work, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
    h, w = rgb.shape[:2]
    lab = _srgb_to_oklab(rgb)
    # 抽样建色板（缩小加速）
    if sample_scale < 1.0:
        small = cv2.resize(lab, (max(1, int(w * sample_scale)), max(1, int(h * sample_scale))),
                           interpolation=cv2.INTER_AREA)
    else:
        small = lab
    wts = _detail_weights(work, sample_scale) if detail_weight else None
    centers = build_palette(small, n_colors, seed=seed, weights=wts,
                            chroma_boost=chroma_boost)
    _idx, lab_q = assign(lab, centers, chroma_boost=chroma_boost)
    rgb_q = _oklab_to_srgb_uint8(lab_q)
    bgr_q = cv2.cvtColor(rgb_q, cv2.COLOR_RGB2BGR)
    palette_rgb = _oklab_to_srgb_uint8(centers.reshape(-1, 1, 3)).reshape(-1, 3)
    n_actual = len(np.unique(rgb_q.reshape(-1, 3), axis=0))
    if return_palette:
        return bgr_q, n_actual, palette_rgb
    return bgr_q, n_actual


def snap_colors(svg_path, palette_rgb):
    """描摹后把每个 path 的 fill 吸回最近的主色板色（几何不动，只归色）。

    为什么需要：vtracer 会在色块交界处自作主张造过渡色，导致量化 96 色却输出几千色。
    把输出颜色映射回原色板后，输出色数才真正等于可控的色板大小。
    """
    import re
    from scipy.cluster.vq import vq
    txt = open(svg_path, encoding="utf-8", errors="ignore").read()
    pal = palette_rgb.astype(np.float32) / 255.0
    pal_lab = _srgb_to_oklab(pal.reshape(-1, 1, 3)).reshape(-1, 3)
    fills = re.findall(r'fill="(#[0-9a-fA-F]{3,6})"', txt)
    uniq = list(set(fills))
    # hex -> rgb -> oklab -> 最近色板
    def hex2rgb(h):
        h = h.lstrip("#")
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        return [int(h[i:i + 2], 16) for i in (0, 2, 4)]
    arr = np.array([hex2rgb(h) for h in uniq], np.float32) / 255.0
    lab = _srgb_to_oklab(arr.reshape(-1, 1, 3)).reshape(-1, 3)
    idx, _ = vq(lab, pal_lab)
    mapping = {}
    for h, ii in zip(uniq, idx):
        r, g, b = palette_rgb[ii]
        mapping[h] = "#%02x%02x%02x" % (int(r), int(g), int(b))
    def repl(m):
        return 'fill="%s"' % mapping.get(m.group(1), m.group(1))
    txt2 = re.sub(r'fill="(#[0-9a-fA-F]{3,6})"', repl, txt)
    open(svg_path, "w", encoding="utf-8", newline="\n").write(txt2)
    return len(set(mapping.values()))


def trace(quant_bgr, dst, speckle=4, color_precision=8, layer_diff=11,
          corner=30, length=2.0, splice=30, path_prec=2, palette_rgb=None):
    import vtracer
    tmp = dst + ".quant.png"
    cv2.imencode(".png", quant_bgr)[1].tofile(tmp)
    vtracer.convert_image_to_svg_py(
        tmp, dst, colormode="color", mode="spline",
        filter_speckle=speckle, color_precision=color_precision,
        layer_difference=layer_diff, corner_threshold=corner,
        length_threshold=length, splice_threshold=splice, path_precision=path_prec)
    os.remove(tmp)
    if palette_rgb is not None:
        snap_colors(dst, palette_rgb)
    return dst


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--colors", type=int, default=128)
    ap.add_argument("--sample-scale", type=float, default=0.5)
    ap.add_argument("--speckle", type=int, default=4)
    ap.add_argument("--cp", type=int, default=8)
    ap.add_argument("--prefilter", type=int, default=0, help="量化前保边去噪直径，0=不做")
    ap.add_argument("--chroma-boost", type=float, default=0.5,
                    help="明度权重，默认0.5；调小更保肤色色相")
    ap.add_argument("--no-detail-weight", action="store_true")
    a = ap.parse_args()
    t0 = time.time()
    bgr = _read_bgr(a.src)
    q, n, pal = quantize(bgr, a.colors, a.sample_scale, return_palette=True,
                         prefilter=a.prefilter, chroma_boost=a.chroma_boost,
                         detail_weight=not a.no_detail_weight)
    trace(q, a.dst, speckle=a.speckle, color_precision=a.cp, palette_rgb=pal)
    import re
    t = open(a.dst, encoding="utf-8", errors="ignore").read()
    fills = set(re.findall(r'fill="(#[0-9a-fA-F]{3,6})"', t))
    print("目标色数=%d 量化后像素色数=%d 输出SVG色数=%d 路径=%d 大小=%.2fMB 耗时=%.1fs"
          % (a.colors, n, len(fills), t.count("<path"),
             os.path.getsize(a.dst) / 1048576.0, time.time() - t0))


if __name__ == "__main__":
    main()
