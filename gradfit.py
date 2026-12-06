# -*- coding: utf-8 -*-
"""【实验模块·未接入主线 v7.22.5】渐变填充原型 —— 实测失败，结论留档。

目标：把「相邻色块成组」换成一条贴着原图拟合的 SVG 线性渐变，让放大后的硬边消失。
做法（已跑通，无错位）：path 形状一律不动，只改 fill → url(#grad)，渐变用 userSpaceOnUse
+ 全局坐标，并把 vtracer 的 translate 烘焙进路径坐标（否则颜色整片错位，PSNR -1.1dB）。

实测结论（蓝鲸徽章图，2000 宽查看）：
  · 逐色块拟合：单块内颜色跨度中位仅 0.006，做渐变等于没做（0 有效区域）。
  · 成组线性拟合：只有 1 组通过残差门槛，替换 357 条 path，PSNR 32.47 → 32.19（-0.28dB）。
  · 加「组包围盒不能太大」约束后完全分不出组：同心色带每条的外接框都横跨整个头部，
    合并即超限 —— 环形渐变用线性渐变根本表达不了，这是本路线的死因。
  · 同图其它方向也试过：AI 超分 +0.31dB（+9s，视觉无差）、色带加密 +0.2dB（视觉无差）、
    提高 EDGE_THR 反而 -0.12~-0.51dB、工作网格 1600→2400 在 2000 宽下 +2.19dB（代价 ×1.9）。

结论：当前「纯色块矢量化」架构下，这张图已到上限。要继续，得换方向（径向渐变拟合 /
区域渐变网格 / 不用色块而用栅格渐变底），不是加个开关能做出来的。
"""渐变填充 v2：把「成组的相邻色块」整体换成一条贴着原图拟合的线性渐变。

和 v1（逐色块）的区别：单块内颜色几乎不变（跨度中位只有 0.006），逐块做渐变等于没做。
真渐变是**跨越十几个色块**的，所以必须先按「颜色相近 + 空间相邻」把色块聚成组，再对整组拟合。

和旧 gradfill.py（v7.17.15，已否决）的区别：那条路是「新画一条路径盖上去」，新路径与
色块边界错位 1~2px，越盖越脏。这一版**一个形状都不动**，只把已有 path 的 fill 从纯色
换成渐变，且渐变用 userSpaceOnUse 全局坐标 → 色块之间的硬边自然消失，零错位风险。
"""
from __future__ import annotations

import re

import numpy as np


# ── 参数（每个都写清调大/调小的后果） ───────────────────────────
GRAD_FILL = 1            # 总开关：1=启用渐变填充，0=完全关闭（退回纯色块）
GRAD_LINK = 0.100        # 两个色档差多少以内算「同一段渐进」；调大=组更大更顺但可能把不同物体连起来
GRAD_SPAN_MAX = 0.220    # 一组颜色最多跨多少；调大=一条渐变覆盖更宽范围（更"大渐变"），过大拟合会失真
GRAD_BOX_MAX = 620.0     # 一组在画面上的对角尺寸上限（px）；调大=允许跨度更大的渐变，调小=只做局部小渐变
GRAD_RESID = 0.030       # 组的线性拟合残差上限；调大=更多组做渐变但可能糊掉弯曲渐变
GRAD_MIN_SPAN = 0.030    # 组内颜色跨度下限；太小说明本来就没渐变，不做
GRAD_MIN_PX = 900        # 组最小像素数；太小拟合不稳
GRAD_SAMPLES = 24000     # 每组最多取多少像素做拟合（控制速度）
GRAD_STOPS = 4           # 渐变档位数（4 档比 2 档更贴 OKLab 曲线，肉眼看不出分段）
GRAD_MAX_DEF = 400       # 最多生成多少个渐变（控体积）


def to_oklab(rgb):
    a = rgb.astype(np.float32) / 255.0
    r, g, b = a[:, :, 0], a[:, :, 1], a[:, :, 2]
    l = 0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b
    m = 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b
    s = 0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b
    l_, m_, s_ = np.cbrt(l), np.cbrt(m), np.cbrt(s)
    return np.stack([
        0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_,
        1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_,
        0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_], 2)


def oklab_to_srgb(lab):
    L, A, B = lab[..., 0], lab[..., 1], lab[..., 2]
    l_ = L + 0.3963377774 * A + 0.2158037573 * B
    m_ = L - 0.1055613458 * A - 0.0638541728 * B
    s_ = L - 0.0894841775 * A - 1.2914855480 * B
    l, m, s = l_ ** 3, m_ ** 3, s_ ** 3
    r = 4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s
    g = -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s
    b = -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s
    return np.clip(np.stack([r, g, b], -1) * 255.0, 0, 255)


def build_groups(labels, cen, link=GRAD_LINK, span_max=GRAD_SPAN_MAX, box_max=GRAD_BOX_MAX,
                 boxes=None):
    """按「颜色相近 + 空间相邻 + 不超出局部范围」把色档聚成组，返回 {root: [members]}

    只用颜色相邻关系会把整个画面串成一个大组（渐变本身的色链是连续的），
    所以必须再加「空间包围盒不能太大」的约束，才能切出一个个局部渐变团。
    """
    n = int(labels.max()) + 1
    pairs = []
    for dy, dx in ((0, 1), (1, 0)):
        a = labels[:(-1 if dy else None), :(-1 if dx else None)].ravel()
        b = labels[(1 if dy else 0):, (1 if dx else 0):].ravel()
        m = a != b
        if m.any():
            pairs.append(np.stack([a[m], b[m]], 1))
    if not pairs:
        return {}
    P = np.concatenate(pairs, 0).astype(np.int32)
    P = np.unique(np.sort(P, 1), axis=0)
    dE = np.linalg.norm(cen[P[:, 0]] - cen[P[:, 1]], axis=1)
    parent = np.arange(n, dtype=np.int32)
    lo = cen.copy()
    hi = cen.copy()
    if boxes is None:
        boxes = np.zeros((n, 4), np.float32)     # x0,y0,x1,y1
    bx = boxes.copy()

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i in np.argsort(dE):
        if dE[i] >= link:
            break
        a, b = int(P[i, 0]), int(P[i, 1])
        ra, rb = find(a), find(b)
        if ra == rb:
            continue
        nlo = np.minimum(lo[ra], lo[rb])
        nhi = np.maximum(hi[ra], hi[rb])
        if float(np.linalg.norm(nhi - nlo)) > span_max:
            continue
        nb = np.array([min(bx[ra][0], bx[rb][0]), min(bx[ra][1], bx[rb][1]),
                       max(bx[ra][2], bx[rb][2]), max(bx[ra][3], bx[rb][3])], np.float32)
        if np.hypot(nb[2] - nb[0], nb[3] - nb[1]) > box_max:
            continue
        parent[rb] = ra
        lo[ra], hi[ra] = nlo, nhi
        bx[ra] = nb
    groups = {}
    for c in range(n):
        groups.setdefault(find(c), []).append(c)
    return {k: v for k, v in groups.items() if len(v) >= 2}


def fit_group(work_lab, labels, members, bbox):
    """对一组的全部像素做线性最小二乘，返回 (geom, stops, resid, span) 或 None"""
    y0, y1, x0, x1 = bbox
    sub = labels[y0:y1 + 1, x0:x1 + 1]
    lut = np.zeros(int(labels.max()) + 1, np.uint8)
    lut[members] = 1
    m = lut[sub].astype(bool)
    if m.sum() < GRAD_MIN_PX:
        return None
    ys, xs = np.nonzero(m)
    ys = ys + y0
    xs = xs + x0
    if len(xs) > GRAD_SAMPLES:
        pick = np.random.default_rng(0).choice(len(xs), GRAD_SAMPLES, replace=False)
        ys, xs = ys[pick], xs[pick]
    col = work_lab[ys, xs]
    cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    sx, sy = max(x1 - x0, 1) / 2.0, max(y1 - y0, 1) / 2.0
    Xn = (xs - cx) / sx
    Yn = (ys - cy) / sy
    A = np.stack([np.ones_like(Xn), Xn, Yn], 1).astype(np.float32)
    coef, *_ = np.linalg.lstsq(A, col.astype(np.float32), rcond=None)
    pred = A @ coef
    resid = float(np.linalg.norm(col - pred, axis=1).mean())
    span = float(np.linalg.norm(pred.max(0) - pred.min(0)))
    if resid > GRAD_RESID or span < GRAD_MIN_SPAN:
        return None
    # 渐变方向：用亮度通道的空间梯度定方向（人眼对明度最敏感）
    gx = float(coef[1][0] * sx)
    gy = float(coef[2][0] * sy)
    if abs(gx) + abs(gy) < 1e-9:
        return None
    norm = np.hypot(gx, gy)
    ux, uy = gx / norm, gy / norm
    # 沿单位方向在像素空间的投影范围
    proj = (xs - cx) * ux + (ys - cy) * uy
    t0, t1 = float(proj.min()), float(proj.max())
    if t1 - t0 < 2.0:
        return None
    px0, py0 = cx + ux * t0, cy + uy * t0
    px1, py1 = cx + ux * t1, cy + uy * t1
    # 端点色：用拟合面在端点处的值（归一化坐标）
    n0 = ((px0 - cx) / sx, (py0 - cy) / sy)
    n1 = ((px1 - cx) / sx, (py1 - cy) / sy)
    e0 = coef[0] + coef[1] * n0[0] + coef[2] * n0[1]
    e1 = coef[0] + coef[1] * n1[0] + coef[2] * n1[1]
    stops = []
    for i in range(GRAD_STOPS):
        t = i / float(GRAD_STOPS - 1)
        c = oklab_to_srgb(e0 * (1 - t) + e1 * t)
        stops.append((t, tuple(int(v) for v in c)))
    return (px0, py0, px1, py1), stops, resid, span


def fit_all(work, labels, pal, progress=None):
    """返回 (grads, stats)。grads: {root: (geom, stops, members, resid, span)}"""
    n = int(labels.max()) + 1
    cnt = np.bincount(labels.ravel(), minlength=n).astype(np.float64)
    lab_w = to_oklab(work)
    lab_flat = lab_w.reshape(-1, 3)
    cen = np.stack([np.bincount(labels.ravel(), lab_flat[:, i], minlength=n) for i in range(3)],
                   1) / np.maximum(cnt, 1)[:, None]
    # 每个色档的空间包围盒（供分组的"局部性"约束用）
    boxes = np.zeros((n, 4), np.float32)
    h, w = labels.shape
    for c in np.unique(labels):
        ys, xs = np.nonzero(labels == c)
        boxes[c] = (xs.min(), ys.min(), xs.max(), ys.max())
    groups = build_groups(labels, cen, GRAD_LINK, GRAD_SPAN_MAX, GRAD_BOX_MAX, boxes)
    if progress:
        progress("渐变填充：把相邻色块聚成 %d 组…" % len(groups))
    grads = {}
    done = 0
    for root, members in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        if len(grads) >= GRAD_MAX_DEF:
            break
        m = np.isin(labels, members)
        ys, xs = np.nonzero(m)
        if len(xs) < GRAD_MIN_PX:
            continue
        bbox = (int(ys.min()), int(ys.max()), int(xs.min()), int(xs.max()))
        r = fit_group(lab_w, labels, members, bbox)
        done += 1
        if r is None:
            continue
        geom, stops, resid, span = r
        grads[root] = (geom, stops, members, resid, span)
    if progress:
        progress("渐变填充：%d 组可用（检查了 %d 组）" % (len(grads), done))
    return grads


def _hex2rgb(h):
    return np.array([int(h[i:i + 2], 16) for i in (1, 3, 5)], np.float32)


_PATH_RE = re.compile(r'<path\b[^>]*?/>', re.S)
_D_RE = re.compile(r'\bd="([^"]+)"')
_NUM = re.compile(r'-?\d*\.?\d+')
_FILL_RE = re.compile(r'fill="(#[0-9a-fA-F]{6})"')
_TR_RE = re.compile(r'transform="translate\(\s*(-?[\d.]+)[ ,]\s*(-?[\d.]+)\s*\)"')


def path_label(d, labels, ox=0.0, oy=0.0):
    """从 path 的 d 反推它覆盖区域属于哪个色档。

    注意：vtracer 输出的是**局部坐标** + transform="translate(dx,dy)"，
    必须先把偏移加上，否则所有 path 都会落到左上角同一个色档上（踩过）。
    """
    import cv2

    nums = [float(v) for v in _NUM.findall(d)]
    if len(nums) < 6 or len(nums) % 2:
        return None
    pts = np.asarray(nums, np.float64).reshape(-1, 2)
    pts[:, 0] += ox
    pts[:, 1] += oy
    h, w = labels.shape
    x0 = max(0, int(np.floor(pts[:, 0].min())))
    y0 = max(0, int(np.floor(pts[:, 1].min())))
    x1 = min(w - 1, int(np.ceil(pts[:, 0].max())))
    y1 = min(h - 1, int(np.ceil(pts[:, 1].max())))
    if x1 <= x0 or y1 <= y0:
        return None
    sub = (pts - [x0, y0]).astype(np.int32)
    m = np.zeros((y1 - y0 + 1, x1 - x0 + 1), np.uint8)
    cv2.fillPoly(m, [sub], 1)
    if not m.any():
        return None
    sel = labels[y0:y1 + 1, x0:x1 + 1][m > 0]
    vals, cnts = np.unique(sel, return_counts=True)
    return int(vals[int(np.argmax(cnts))])


def _bake_translate(d, ox, oy):
    """把 translate 偏移直接加进路径坐标（坐标本来就全是绝对 M/C，数字两两成对）。

    必须烘焙：渐变用 userSpaceOnUse + 全局坐标，而 path 若保留 translate，
    它的局部坐标系与渐变坐标系差一个平移，颜色会整片错位（踩过，PSNR -1.1dB）。
    """
    if ox == 0.0 and oy == 0.0:
        return d
    state = {"i": 0}

    def rep(m):
        i = state["i"]
        state["i"] = i + 1
        v = float(m.group(0))
        v += ox if i % 2 == 0 else oy
        s = ("%.2f" % v).rstrip("0").rstrip(".")
        return s if s not in ("", "-0") else "0"

    return _NUM.sub(rep, d)


def apply_by_path(svg, grads, labels, pal):
    """按 path 的几何归属替换 fill：属于渐变组的换成 url(#gN)，其余原样。

    不能用「按颜色批量替换」——同一个色档会在画面不同位置出现，按颜色替换会把
    别处的色块也套上这组渐变（实测 PSNR 掉 1.07dB）。
    """
    if not grads:
        return svg, 0, 0
    lab2gid = {}
    defs = []
    for i, (root, (geom, stops, members, resid, span)) in enumerate(grads.items()):
        gid = "gf%d" % i
        x1, y1, x2, y2 = geom
        st = "".join('<stop offset="%.2f" stop-color="#%02x%02x%02x"/>' % (t, r, g, b)
                     for t, (r, g, b) in stops)
        defs.append('<linearGradient id="%s" gradientUnits="userSpaceOnUse" x1="%.1f" '
                    'y1="%.1f" x2="%.1f" y2="%.1f">%s</linearGradient>'
                    % (gid, x1, y1, x2, y2, st))
        for m in members:
            lab2gid[int(m)] = gid
    nrep = 0

    def repl(mo):
        nonlocal nrep
        tag = mo.group(0)
        dm = _D_RE.search(tag)
        if not dm:
            return tag
        tm = _TR_RE.search(tag)
        ox, oy = (float(tm.group(1)), float(tm.group(2))) if tm else (0.0, 0.0)
        lb = path_label(dm.group(1), labels, ox, oy)
        gid = lab2gid.get(lb) if lb is not None else None
        if not gid:
            return tag
        new, k = _FILL_RE.subn('fill="url(#%s)"' % gid, tag, count=1)
        if not k:
            return tag
        # 烘焙平移并去掉 transform，使它与全局坐标系的渐变对齐
        new = _D_RE.sub('d="%s"' % _bake_translate(dm.group(1), ox, oy), new, count=1)
        new = _TR_RE.sub("", new)
        nrep += 1
        return new

    cut = svg.find('<g id="line-art-layer"')
    if cut > 0:
        head, tail = svg[:cut], svg[cut:]
    else:
        head, tail = svg, ""
    head = _PATH_RE.sub(repl, head)
    out = head + tail
    block = "<defs>" + "".join(defs) + "</defs>"
    out = out.replace("<title>", block + "<title>", 1)
    return out, len(defs), nrep
