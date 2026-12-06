# -*- coding: utf-8 -*-
"""对 vtracer 已有的色块 path 做「几何重拟合」：位置不动，只把边缘改成 L/A/Q/C。

和 stage_c_geo 的区别：这里保留 vtracer 的全部色块（细节不丢），
只把每个 path 的边界点列重新拟合成更顺滑的基元，重点把短碎 C 变成圆弧。

参数说明：
  --tol：拟合误差（px）。调大→更多圆弧更顺但可能偏；调小→贴原边缘、圆弧少。
  --smooth：边界平滑（px）。调大→毛刺少但细角被磨圆；调小→细节保留但可能毛糙。
  --corner：角点角度（度）。调大→角点少、弧更长；调小→切得碎、更贴原形状。
"""
import argparse
import math
import re
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, r"F:/DSH-Work/workspace/img2svg")
import geom_trace as gt

CMD_RE = re.compile(r"([MmLlHhVvCcSsQqTtAaZz])([^MmLlHhVvCcSsQqTtAaZz]*)")
NUM_RE = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?")


def _nums(s):
    return [float(x) for x in NUM_RE.findall(s)]


def _bezier(p0, c1, c2, p3, n=7):
    t = np.linspace(0.0, 1.0, n)[:, None]
    a, b, c, d = map(lambda p: np.asarray(p, np.float64), (p0, c1, c2, p3))
    return ((1 - t) ** 3 * a + 3 * (1 - t) ** 2 * t * b
            + 3 * (1 - t) * t ** 2 * c + t ** 3 * d)


def subpaths(d):
    """把一条 d 拆成若干闭合点列（遇到新的 M 切开）。"""
    out, cur, pts = [], None, []
    for m in CMD_RE.finditer(d):
        cmd, v = m.group(1), _nums(m.group(2))
        if cmd in ("M", "m"):
            if cur is not None and len(pts) >= 4:
                out.append(np.asarray(pts, np.float64))
            cur = (v[0], v[1]) if len(v) >= 2 else (0.0, 0.0)
            pts = [cur]
        elif cmd in ("L", "l") and len(v) >= 2:
            cur = (v[-2], v[-1])
            pts.append(cur)
        elif cmd in ("C", "c") and len(v) >= 6:
            for k in range(0, len(v), 6):
                c1, c2, p3 = (v[k], v[k + 1]), (v[k + 2], v[k + 3]), (v[k + 4], v[k + 5])
                seg = _bezier(cur, c1, c2, p3)
                pts.extend(seg[1:])
                cur = tuple(p3)
        elif cmd in ("H", "V", "h", "v") and v:
            cur = (v[-1], cur[1]) if cmd in ("H", "h") else (cur[0], v[-1])
            pts.append(cur)
        elif cmd in ("Z", "z"):
            if pts and cur is not None:
                pts.append(np.asarray(cur, np.float64))
    if cur is not None and len(pts) >= 4:
        out.append(np.asarray(pts, np.float64))
    return out


def refit_svg(text, tol=2.0, smooth=1.2, corner=70.0,
              min_area=1.0, min_len=1.0):
    pat = re.compile(r'(<path\b[^>]*?\bd=")([^"]*)(")', re.S)
    stats = {"paths": 0, "subpaths": 0, "kept": 0, "arcs": 0}

    def repl(m):
        subs = subpaths(m.group(2))
        if not subs:
            return m.group(0)
        stats["paths"] += 1
        stats["subpaths"] += len(subs)
        newsubs = []
        for P in subs:
            try:
                d = gt._fit_closed(P, tol, corner, smooth,
                                   min_area=min_area, min_len=min_len)
            except Exception:
                d = ""
            if d:
                newsubs.append(d)
                stats["arcs"] += d.count(" A ")
        stats["kept"] += len(newsubs)
        if not newsubs:
            return m.group(0)
        return m.group(1) + " ".join(newsubs) + m.group(3)

    return pat.sub(repl, text), stats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--tol", type=float, default=2.0)
    ap.add_argument("--smooth", type=float, default=1.2)
    ap.add_argument("--corner", type=float, default=70.0)
    ap.add_argument("--min-area", type=float, default=1.0)
    ap.add_argument("--min-len", type=float, default=1.0)
    a = ap.parse_args()
    txt = Path(a.src).read_text(encoding="utf-8")
    new, st = refit_svg(txt, a.tol, a.smooth, a.corner, a.min_area, a.min_len)
    Path(a.dst).write_text(new, encoding="utf-8")
    print(f"重拟合：{st['paths']} 条 path / {st['subpaths']} 条子轮廓 → "
          f"保留 {st['kept']} 条，圆弧 {st['arcs']} 条")


if __name__ == "__main__":
    main()
