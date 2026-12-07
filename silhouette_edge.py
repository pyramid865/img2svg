# -*- coding: utf-8 -*-
"""精准补线 v9.4：只补「原图有描边、成品丢了、旁边是白背景」的那一小段（silhouette_edge.py）。

为什么改（2026-12-07 用户实测反馈）：
  v9.3 把整条「非白度」外轮廓都描一遍，结果：
    1) 沿灰色地面和白色区的交界画出锯齿线（像素台阶），用户明确说「下面这些地方不需要线」；
    2) 左膝上缘已经有深色边的地方又叠一条，显得「线不直」。

v9.4 判据（三个条件同时满足才补）：
  A. 原图这里本来就有深色描边（min(RGB) < 150）——说明作者画了线；
  B. 当前 SVG 渲染出来这里没有深色像素（11x11 窗口深色占比 < 5%）——说明确实丢了；
  C. 这里离灰色地面足够远（地面掩膜膨胀 12px 后仍不覆盖）——绝不碰灰白交界的锯齿。
  掩膜本身也从「非白度」改成「偏冷低彩亮色 = 白底/灰地面」从图像边缘漫水，
  剩余部分才是人物；这样地面不会被算进人物轮廓。

补出来的段用样条平滑（不再是逐像素折线），所以线是顺的、不会一节一节。

接口保持兼容：add_outline(svg_path, image_path, color, width, backup, selective)。
selective 参数保留但已不再使用（新判据恒生效）。
"""
from __future__ import annotations

import io
import shutil

import numpy as np


def _load_rgb(src):
    from PIL import Image
    if isinstance(src, str):
        return np.asarray(Image.open(src).convert("RGB"))
    if hasattr(src, "convert"):
        return np.asarray(src.convert("RGB"))
    return np.asarray(src)


def _person_mask(rgb: np.ndarray):
    """返回 (人物掩膜, 背景掩膜, 灰色地面掩膜)。"""
    import cv2
    a = np.asarray(rgb, np.uint8)
    R = a[:, :, 0].astype(np.int16)
    B = a[:, :, 2].astype(np.int16)
    mn = a.min(axis=2)
    mx = a.max(axis=2)
    # 白底 / 灰地面：亮、低彩、且偏冷（灰地面通常 B >= R；肤色是暖色 R > B）
    bglike = ((mn >= 150) & ((B - R) >= 3) & ((mx - mn) <= 40)) | \
             ((mn >= 250) & ((mx - mn) <= 6))
    n, lab = cv2.connectedComponents(bglike.astype(np.uint8), connectivity=4)
    border = (set(lab[0, :]) | set(lab[-1, :]) |
              set(lab[:, 0]) | set(lab[:, -1])) - {0}
    bg = np.isin(lab, list(border))
    fg = (~bg).astype(np.uint8) * 255
    fg = cv2.morphologyEx(fg, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    cnts, _ = cv2.findContours(fg, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cnts:
        return None, bg, None
    main = max(cnts, key=cv2.contourArea)
    person = np.zeros_like(fg)
    cv2.drawContours(person, [main], -1, 255, -1)
    ground = (bg & (mn < 245)).astype(np.uint8)
    # 12px 膨胀：灰白交界附近的白缝隙也算地面边缘，一律不补线
    ground = cv2.dilate(ground, np.ones((25, 25), np.uint8)) > 0
    return person > 0, bg, ground


def _contour_points(person: np.ndarray) -> "np.ndarray | None":
    import cv2
    cnts, _ = cv2.findContours(person.astype(np.uint8) * 255,
                               cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not cnts:
        return None
    main = max(cnts, key=cv2.contourArea)
    return main.reshape(-1, 2).astype(np.float64)


def _outward_normals(pts: np.ndarray) -> np.ndarray:
    nrm = np.zeros_like(pts)
    n = len(pts)
    for i in range(n):
        p0, p1 = pts[(i - 5) % n], pts[(i + 5) % n]
        t = p1 - p0
        t /= np.linalg.norm(t) + 1e-6
        nrm[i] = (-t[1], t[0])
    c = pts.mean(axis=0)
    for i in range(n):
        if np.dot(pts[i] + nrm[i] * 8 - c, nrm[i]) < \
           np.dot(pts[i] - nrm[i] * 8 - c, -nrm[i]):
            nrm[i] = -nrm[i]
    return nrm


def _render_rgb(svg_path: str, size=None) -> "np.ndarray | None":
    try:
        import resvg_py
        from PIL import Image
        data = resvg_py.svg_to_bytes(svg_path=svg_path, background="#ffffff")
        im = Image.open(io.BytesIO(data)).convert("RGB")
        if size is not None and im.size != tuple(size):
            im = im.resize(tuple(size), Image.LANCZOS)
        return np.asarray(im)
    except Exception:
        return None


def _missing_runs(rgb: np.ndarray, svg_rgb: np.ndarray, ground: np.ndarray,
                  pts: np.ndarray, radius: int = 5) -> list:
    """挑出原图有线、成品没线、且不贴地面的连续轮廓点段。"""
    if ground is None:
        ground = np.zeros(rgb.shape[:2], bool)
    orig_dark = rgb.min(axis=2) < 150
    svg_dark = svg_rgb.min(axis=2) < 170
    h, w = orig_dark.shape
    need = []
    for i, (x, y) in enumerate(pts):
        xx, yy = int(round(x)), int(round(y))
        if not (0 <= xx < w and 0 <= yy < h):
            continue
        if ground[yy, xx]:
            continue
        x0, x1 = max(0, xx - radius), min(w, xx + radius + 1)
        y0, y1 = max(0, yy - radius), min(h, yy + radius + 1)
        if orig_dark[y0:y1, x0:x1].mean() < 0.04:
            continue          # 原图本来就没画这条线
        if svg_dark[y0:y1, x0:x1].mean() > 0.05:
            continue          # 成品里已经有线，别叠
        need.append(i)
    if not need:
        return []
    need = np.asarray(need, dtype=int)
    order = np.argsort(need)
    runs, cur = [], []
    for v in need[order]:
        if cur and v != cur[-1] + 1:
            runs.append(cur)
            cur = []
        cur.append(int(v))
    if cur:
        runs.append(cur)
    n = len(pts)
    if len(runs) > 1 and runs[0][0] == 0 and runs[-1][-1] == n - 1:
        runs = [runs[-1] + runs[0]] + runs[1:-1]
    return [r for r in runs if len(r) >= 8]


def _smooth(seg: np.ndarray) -> np.ndarray:
    """样条平滑；scipy 不在时退化为三点滑动平均。"""
    try:
        from scipy.interpolate import splprep, splev
        tck, u = splprep([seg[:, 0], seg[:, 1]], s=len(seg) * 0.7, k=3)
        cnt = max(12, len(seg) // 3)
        return np.array(splev(np.linspace(u[0], u[-1], cnt), tck)).T
    except Exception:
        k = 2
        padded = np.vstack([seg[:k], seg, seg[-k:]])
        out = np.array([padded[i:i + 2 * k + 1].mean(axis=0)
                        for i in range(len(seg))])
        return out[::2]


def _path_d(seg: np.ndarray) -> str:
    s = _smooth(seg)
    return "M%.1f %.1f " % (s[0, 0], s[0, 1]) + \
        " ".join("L%.1f %.1f" % (q[0], q[1]) for q in s[1:])


def outline_path(src, eps: float = 1.5) -> "tuple[str, int] | None":
    """兼容旧接口：返回整条人物外轮廓 path（不用于选择性补线）。"""
    rgb = _load_rgb(src)
    person, _, _ = _person_mask(rgb)
    if person is None:
        return None
    pts = _contour_points(person)
    if pts is None or len(pts) < 3:
        return None
    return "M%d %d " % (pts[0, 0], pts[0, 1]) + \
        " ".join("L%d %d" % (q[0], q[1]) for q in pts[1:]) + " Z", len(pts)


def add_outline(svg_path: str, image_path: str,
                color: str = "#9c7a66", width: float = 2.0,
                backup: bool = True, selective: bool = False) -> dict:
    """在已有 SVG 上补回丢失的人物描边（原地修改）。返回统计信息。"""
    rgb = _load_rgb(image_path)
    person, _, ground = _person_mask(rgb)
    if person is None:
        return dict(ok=False, reason="no silhouette found")
    pts = _contour_points(person)
    if pts is None or len(pts) < 8:
        return dict(ok=False, reason="outline too small")
    rend = _render_rgb(svg_path, size=(rgb.shape[1], rgb.shape[0]))
    if rend is None:
        return dict(ok=False, reason="cannot render svg")
    runs = _missing_runs(rgb, rend, ground, pts)
    if not runs:
        return dict(ok=False, reason="no missing outline segments")
    parts = []
    for r in runs:
        parts.append(
            '<path d="%s" fill="none" stroke="%s" stroke-width="%s" '
            'stroke-linecap="round" stroke-linejoin="round"/>' %
            (_path_d(pts[r]), color, width))
    if backup:
        try:
            shutil.copy2(svg_path, svg_path + ".bak")
        except Exception:
            pass
    with open(svg_path, encoding="utf-8") as f:
        s = f.read()
    if "</svg>" not in s:
        return dict(ok=False, reason="invalid svg")
    s = s.replace("</svg>", "\n".join(parts) + "\n</svg>")
    with open(svg_path, "w", encoding="utf-8") as f:
        f.write(s)
    return dict(ok=True, points=sum(len(r) for r in runs),
                segments=len(runs), total=len(pts), color=color, width=width,
                mode="smart-v9.4")
