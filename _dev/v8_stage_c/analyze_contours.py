# -*- coding: utf-8 -*-
"""统计 SVG 里所有子轮廓的面积/周长分布，为「按轮廓大小自动选圆弧强度」定阈值。

用法：python analyze_contours.py a.svg b.svg ...
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from refit import subpaths

CMD_RE = __import__("re").compile(r'(<path\b[^>]*?\bd=")([^"]*)(")', __import__("re").S)


def poly_area(P):
    P = np.asarray(P, np.float64)
    return 0.5 * abs(float(np.dot(P[:-1, 0], P[1:, 1]) - np.dot(P[:-1, 1], P[1:, 0])))


def poly_perim(P):
    P = np.asarray(P, np.float64)
    return float(np.hypot(*np.diff(P, axis=0).T).sum())


def analyze(path):
    import re
    txt = Path(path).read_text(encoding="utf-8")
    areas, perims, sizes = [], [], []
    for m in CMD_RE.finditer(txt):
        for P in subpaths(m.group(2)):
            areas.append(poly_area(P))
            perims.append(poly_perim(P))
            sizes.append(len(P))
    a = np.asarray(areas)
    p = np.asarray(perims)
    print(f"\n=== {Path(path).name} ===")
    print(f"子轮廓总数: {len(a)}")
    if not len(a):
        return
    for q in (10, 25, 50, 75, 90, 95, 99):
        print(f"  面积 p{q:02d}: {np.percentile(a, q):8.1f} px^2   周长 p{q:02d}: {np.percentile(p, q):8.1f} px")
    for thr in (4, 9, 16, 36, 64, 144, 400, 1000):
        print(f"  面积 < {thr:5d}: {int((a < thr).sum()):6d} 条 ({100.0*(a<thr).mean():5.1f}%)")
    print(f"  面积合计: {a.sum():.0f} px^2  中位面积: {np.median(a):.1f}")


if __name__ == "__main__":
    for f in sys.argv[1:]:
        analyze(f)
