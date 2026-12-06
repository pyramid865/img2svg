# -*- coding: utf-8 -*-
"""少色设计稿引擎 (MODE_CARD) —— 自研实现，专攻赛璐璐 / 卡片 / Logo / 设计稿。

为什么需要它（与项目里其它引擎的分工）：
  项目已有的 fusion / linefirst / v9 等引擎都是「保真描摹」路线 —— 忠实画出
  每一层渐变，适合照片 / 厚涂 / 群像（颜色多是真结构）。
  但对**少色硬边设计稿**（卡片、赛璐璐、图标、带黑字线稿的平面设计），
  保真路线会把抗锯齿边缘画成一堆碎色块，反而不如「先锁线稿再归纳」干净。

本引擎把逆向工具包总结出的 6 步方法用**完全自研代码**重写（零复制搬运，
不引用桌面工具包 / 任何上游项目源码），只依赖本机 numpy / cv2：

  0 保边去噪       双边滤波，去纸纹/JPEG噪点但保留细线
  1 K 色量化       对去噪图 k-means 取色板，最近邻分配
  2 锁暗芯线稿     原图暗芯像素直接锁进最深色，不被滤波/合并吃掉
  3 碎块环带合并   小连通域并入邻接主色（环带众数投票），暗色豁免；不留白洞
  4 轮廓拟合       角点感知 Douglas-Peucker（转角>阈值的锚点永不删）
                   + 缓转段中点二次贝塞尔 + 可选最小二乘圆弧
  5 补缝层         每条填充路径前加同色 2px 圆头描边，填掉色块间亚像素缝

接口：trace(rgb, colors=18, ...) -> dict(svg, w, h, colors, paths, ...)
"""
from __future__ import annotations

import io
import math
import os
import tempfile

import numpy as np
import cv2

LUM = np.array([0.299, 0.587, 0.114], dtype=np.float64)


def _f(v) -> str:
    return "%.2f" % round(float(v), 2)


def _fit_circle(pts):
    """Kasa 代数圆拟合，返回 (cx, cy, r)；点数不足或退化返回 None。"""
    if len(pts) < 3:
        return None
    P = np.asarray(pts, dtype=np.float64)
    A = np.c_[2 * P, np.ones(len(P))]
    b = (P ** 2).sum(axis=1)
    try:
        sol, *_ = np.linalg.lstsq(A, b, rcond=None)
    except np.linalg.LinAlgError:
        return None
    cx, cy, c0 = sol
    r2 = c0 + cx * cx + cy * cy
    return (cx, cy, math.sqrt(r2)) if r2 > 0 else None


def _corner_dp(cnt, eps, theta=30.0):
    """角点感知 Douglas-Peucker：转角 > theta 的顶点作锚点永不删除，
    相邻锚点之间分段独立 DP；无角点时退化为普通闭合 DP。"""
    pts = cnt.reshape(-1, 2).astype(np.float64)
    n = len(pts)
    if n < 8:
        return cv2.approxPolyDP(cnt, eps, True).reshape(-1, 2)
    sharp = []
    for i in range(n):
        p, c, q = pts[i - 1], pts[i], pts[(i + 1) % n]
        if np.linalg.norm(c - p) < 1.0:
            sharp.append(False)
            continue
        a1 = math.atan2(c[1] - p[1], c[0] - p[0])
        a2 = math.atan2(q[1] - c[1], q[0] - c[0])
        d = abs((a2 - a1 + math.pi) % (2 * math.pi) - math.pi)
        sharp.append(d > math.radians(theta))
    idx = [i for i, v in enumerate(sharp) if v]
    if len(idx) < 2:
        return cv2.approxPolyDP(cnt, eps, True).reshape(-1, 2)
    out = []
    for t in range(len(idx)):
        a_, b_ = idx[t], idx[(t + 1) % len(idx)]
        seg = pts[a_:b_ + 1] if b_ > a_ else np.vstack([pts[a_:], pts[:b_ + 1]])
        seg = cv2.approxPolyDP(seg.astype(np.float32).reshape(-1, 1, 2), eps, False).reshape(-1, 2)
        out.append(seg)
    out.append(pts[idx[0]:idx[0] + 1])
    return np.vstack(out)


def _smooth_path(pts, theta=30.0, arc=False, arc_tol=0.8):
    """闭合折线 -> 角点保留的中点二次贝塞尔串（可选圆弧替换）。"""
    n = len(pts)
    if n < 3:
        return None
    if arc and n >= 6:
        fc = _fit_circle(pts)
        if fc is not None:
            cx, cy, r = fc
            P = np.asarray(pts, dtype=np.float64)
            res = np.abs(np.hypot(P[:, 0] - cx, P[:, 1] - cy) - r)
            if 2 <= r <= 3000 and res.max() <= max(arc_tol, r * 0.02):
                return ("M %s %s A %s %s 0 1 1 %s %s A %s %s 0 1 1 %s %s Z"
                        % (_f(cx), _f(cy - r), _f(r), _f(r), _f(cx), _f(cy + r),
                           _f(r), _f(r), _f(cx), _f(cy - r)))
    sharp = []
    for i in range(n):
        p, c, q = pts[i - 1], pts[i], pts[(i + 1) % n]
        a1 = math.atan2(c[1] - p[1], c[0] - p[0])
        a2 = math.atan2(q[1] - c[1], q[0] - c[0])
        sharp.append(abs((a2 - a1 + math.pi) % (2 * math.pi) - math.pi) > math.radians(theta))
    if not any(sharp):
        mids = [((pts[i][0] + pts[(i + 1) % n][0]) / 2.0,
                 (pts[i][1] + pts[(i + 1) % n][1]) / 2.0) for i in range(n)]
        out = ["M", _f(mids[0][0]), _f(mids[0][1])]
        for i in range(n):
            c = pts[(i + 1) % n]
            e = mids[(i + 1) % n]
            out += ["Q", _f(c[0]), _f(c[1]), _f(e[0]), _f(e[1])]
        return " ".join(out + ["Z"])
    s = sharp.index(True)
    out = ["M", _f(pts[s][0]), _f(pts[s][1])]
    chain = []
    idx = (s + 1) % n
    while idx != s:
        if sharp[idx]:
            if chain:
                for k in range(len(chain) - 1):
                    v, w = chain[k], chain[k + 1]
                    out += ["Q", _f(v[0]), _f(v[1]), _f((v[0] + w[0]) / 2), _f((v[1] + w[1]) / 2)]
                v = chain[-1]
                out += ["Q", _f(v[0]), _f(v[1]), _f(pts[idx][0]), _f(pts[idx][1])]
            else:
                out += ["L", _f(pts[idx][0]), _f(pts[idx][1])]
            chain = []
        else:
            chain.append(pts[idx])
        idx = (idx + 1) % n
    if chain:
        for k in range(len(chain) - 1):
            v, w = chain[k], chain[k + 1]
            out += ["Q", _f(v[0]), _f(v[1]), _f((v[0] + w[0]) / 2), _f((v[1] + w[1]) / 2)]
        v = chain[-1]
        out += ["Q", _f(v[0]), _f(v[1]), _f(pts[s][0]), _f(pts[s][1])]
    else:
        out += ["L", _f(pts[s][0]), _f(pts[s][1])]
    return " ".join(out + ["Z"])


def _consolidate(centers, min_dist=18.0, dark_lum=80.0):
    """保守合并近色 + 暗色归一为最深色（保线稿连通）。"""
    cs = [np.round(c).astype(float) for c in centers]
    darks = [c for c in cs if c @ LUM < dark_lum]
    if len(darks) > 1:
        keep = min(darks, key=lambda c: c @ LUM)
        cs = [c for c in cs if c @ LUM >= dark_lum] + [keep]
    while len(cs) > 2:
        best = None
        for i in range(len(cs)):
            for j in range(i + 1, len(cs)):
                d = float(np.linalg.norm(cs[i] - cs[j]))
                if best is None or d < best[0]:
                    best = (d, i, j)
        if best is None or best[0] >= min_dist:
            break
        _, i, j = best
        cs = [c for k, c in enumerate(cs) if k not in (i, j)] + [(cs[i] + cs[j]) / 2.0]
    return np.round(cs).astype(int)


def trace(rgb: np.ndarray, colors: int = 18, denoise: bool = True,
          line_lock: bool = True, line_thr: float = 100.0,
          min_area: int = 24, eps: float = 1.2, seam: float = 2.0,
          arc: bool = False, progress=None) -> dict:
    """把少色设计稿转成同色描边补缝的纯色块 SVG。

    参数全部有明确作用（见参数说明书）：
      colors     k-means 的目标色数；调大→层次多但碎，调小→更干净但吃细节
      denoise    双边保边去噪开关；设计稿有纸纹/噪点时开
      line_lock  把原图暗芯锁进最深色；设计稿黑字线稿必须开
      line_thr   暗芯亮度阈值；调大→线锁得粗会吃中间色，调小→细线断
      min_area   碎块合并的面积门槛；调大→更干净但吃小色点，调小→保细节但碎
      eps        轮廓简化容差；调大→路径点少但边缘糙，调小→贴合但文件大
      seam       补缝描边宽度(px)；0=关闭，2=标准
      arc        是否用圆弧替换缓转段；几何图形(圆/弧)多时开
    """
    def step(msg):
        if progress:
            try:
                progress(msg)
            except Exception:
                pass

    im = np.asarray(rgb).astype(np.uint8)
    H, W = im.shape[:2]

    # 0 保边去噪
    if denoise:
        sm = cv2.bilateralFilter(im, 9, 40, 9).astype(np.int32)
    else:
        sm = im.astype(np.int32)
    step("保边去噪 + %d 色量化…" % colors)

    # 1 K 色量化
    flat = sm.reshape(-1, 3).astype(np.float32)
    n = len(flat)
    sub = flat[np.random.RandomState(0).choice(n, min(150000, n), replace=False)]
    k = max(2, min(int(colors), 256))
    _, _, centers = cv2.kmeans(
        sub, k, None,
        (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 0.5),
        3, cv2.KMEANS_PP_CENTERS)
    centers = _consolidate(centers, min_dist=min(18.0, 255.0 / max(k, 1) * 2.0))
    palrgb = np.round(centers).astype(np.int32)
    K = len(palrgb)
    lums = palrgb.astype(np.float64) @ LUM
    dark = lums < 100.0

    lab = np.empty(n, dtype=np.int32)
    for i in range(0, n, 500000):
        chunk = flat[i:i + 500000]
        dist = ((chunk[:, None, :] - palrgb[None, :, :]) ** 2).sum(axis=2)
        lab[i:i + 500000] = dist.argmin(axis=1)
    lab = lab.reshape(H, W)
    dark_idx = int(np.argmin(lums))

    # 2 锁暗芯线稿
    if line_lock:
        core = (im.astype(np.float64) @ LUM < line_thr).astype(np.uint8)
        core = cv2.morphologyEx(core, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
        lab[core > 0] = dark_idx
        step("锁定暗芯线稿（%d 像素）…" % int(core.sum()))

    # 2b 暗色线修复 + 3 碎块环带合并（暗色豁免）
    if dark.any():
        dm = dark[lab].astype(np.uint8)
        grown = cv2.dilate(dm, np.ones((3, 3), np.uint8))
        lum_img = sm.astype(np.float64) @ LUM
        lab[(grown > 0) & (dm == 0) & (lum_img < 170)] = dark_idx
        for j in np.where(dark)[0]:
            mj = (lab == j).astype(np.uint8)
            lab[cv2.morphologyEx(mj, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)) > 0] = j

    kernel = np.ones((9, 9), np.uint8)
    for _ in range(2):
        smalls = []
        for j in range(K):
            if dark[j]:
                continue
            nn, cc, stats, _ = cv2.connectedComponentsWithStats((lab == j).astype(np.uint8), 8)
            for comp in range(1, nn):
                if stats[comp, cv2.CC_STAT_AREA] < min_area:
                    x, y, w, h = stats[comp, :4]
                    smalls.append((j, comp, cc, x, y, w, h))
        if not smalls:
            break
        for j, comp, cc, x, y, w, h in smalls:
            x0, y0 = max(0, x - 4), max(0, y - 4)
            x1, y1 = min(W, x + w + 4), min(H, y + h + 4)
            mc = (cc[y0:y1, x0:x1] == comp).astype(np.uint8)
            ring = cv2.dilate(mc, kernel) & (1 - mc)
            votes = np.bincount(lab[y0:y1, x0:x1][ring > 0], minlength=K)
            votes[j] = 0
            if votes.sum() == 0:
                continue
            sub_lab = lab[y0:y1, x0:x1]
            sub_lab[mc > 0] = int(votes.argmax())
    step("碎块归并使色块连成大面…")

    # 4 分色连通域 + 孔洞 + 曲线拟合
    regions = []
    dropped = 0
    for j in np.argsort(lums):  # 亮→暗，线稿最后画
        j = int(j)
        hexc = "#%02x%02x%02x" % tuple(int(v) for v in palrgb[j])
        nn, cc, stats, _ = cv2.connectedComponentsWithStats((lab == j).astype(np.uint8), 8)
        for comp in range(1, nn):
            if stats[comp, cv2.CC_STAT_AREA] < (2 if dark[j] else 8):
                dropped += 1
                continue
            m = (cc == comp).astype(np.uint8)
            cnts, hier = cv2.findContours(m, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
            if hier is None:
                continue
            eps_j = eps * (0.4 if dark[j] else 1.0)
            subs = []
            for ct in cnts:
                area = cv2.contourArea(ct)
                ap = _corner_dp(ct, eps_j).reshape(-1, 2) + 0.5
                s = _smooth_path(ap, arc=arc)
                if s:
                    subs.append(s)
            if subs:
                regions.append((hexc, " ".join(subs)))
    step("角点感知轮廓拟合（%d 块）…" % len(regions))

    # 5 序列化：补缝层在前，填充层在后
    parts = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d">'
             % (W, H, W, H)]
    if seam > 0:
        for c, d in regions:
            parts.append('<path d="%s" fill="none" stroke="%s" stroke-width="%s" '
                         'stroke-linejoin="round" stroke-linecap="round"/>'
                         % (d, c, _f(seam)))
    for c, d in regions:
        parts.append('<path d="%s" fill="%s" fill-rule="evenodd"/>' % (d, c))
    parts.append("</svg>")
    svg = "\n".join(parts)
    step("输出 SVG…")

    return dict(svg=svg, w=W, h=H, colors=K, paths=len(regions),
                dropped=dropped, palette=[c for c, _ in regions])


# --------------------------------------------------------------------------- #
# v9 画质底座版（v8.3.0 起为 CARD 默认路径）
# --------------------------------------------------------------------------- #
def trace_quality(rgb, colors: int = 18, progress=None, chroma_boost: float = 0.2):
    """用 v9 的画质底座做少色设计稿：先照原图描清楚，再只在 SVG 层合并颜色。

    与上面的 trace() 是两条路径：
      trace()        = 图像层 k-means 砍色 + 锁暗芯（纯几何/Logo 时干净，但会吃五官）
      trace_quality()= 保边平滑 → vtracer 直接描原图 → SVG 层降色 → 边界平滑
                       （五官/花钿/细线全保留，实测对齐嘻嘻宝；少色稿默认走这条）

    这样把 v9 的画质能力搬进 CARD，而不是靠 auto 绕开 CARD 到 v9。
    走文件接口是为复用 v9_engine（它接受路径 + 需要临时 png 做保边平滑）。
    """
    def step(msg):
        if progress:
            try:
                progress(msg)
            except Exception:
                pass

    im = np.asarray(rgb).astype(np.uint8)
    H, W = im.shape[:2]
    td = tempfile.mkdtemp(prefix="cardq_")
    src_png = os.path.join(td, "src.png")
    dst_svg = os.path.join(td, "out.svg")
    try:
        cv2.imencode(".png", cv2.cvtColor(im, cv2.COLOR_RGB2BGR))[1].tofile(src_png)
        import v9_engine as _v9
        r = _v9.trace(src_png, dst_svg, progress=progress, colors=int(colors),
                      chroma_boost=chroma_boost)
        with io.open(dst_svg, "r", encoding="utf-8", errors="ignore") as fh:
            svg = fh.read()
    except Exception as exc:
        # 万一描摹底座不可用，退回老几何路径，不让程序崩（画质略降但可用）
        step("v9 底座不可用（%s），回退到几何引擎" % type(exc).__name__)
        return trace(rgb, colors=colors, progress=progress)
    finally:
        for p in (src_png, dst_svg):
            try:
                os.remove(p)
            except OSError:
                pass
        try:
            os.rmdir(td)
        except OSError:
            pass

    step("CARD 已按 v9 底座完成（%d 色）" % r["colors"])
    return dict(svg=svg, w=W, h=H, colors=r["colors"], paths=r["paths"],
                dropped=0, palette=r.get("palette", []), source="v9base")
