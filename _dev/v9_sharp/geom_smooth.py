# -*- coding: utf-8 -*-
"""几何平滑：只动 v9 路径的形状，不动任何颜色。

为什么需要：v9 的颜色已经对了（肤色/眼睛都对），但边界是像素台阶，放大看就是毛糙。
这里把每条路径的曲线采样成折线，做「保拐角」的拉普拉斯平滑（尖角不动、缓弯抹平），
再原样以折线输出。颜色、层叠顺序、路径条数都不变。
"""
import re
import sys
from pathlib import Path

import numpy as np

NUM = r"-?\d+(?:\.\d+)?"
CMD = re.compile(r"([MCZ])([^MCZ]*)")


def parse_path(d, samples=3):
    """把 d 拆成若干闭合折线（保持原有子路径顺序）。"""
    lines = []
    cur = None
    for cmd, body in CMD.findall(d):
        nums = [float(v) for v in re.findall(NUM, body)]
        if cmd == "M":
            for i in range(0, len(nums) - 1, 2):
                cur = [(nums[i], nums[i + 1])]
                lines.append(cur)
        elif cmd == "C":
            for i in range(0, len(nums) - 5, 6):
                x1, y1, x2, y2, x3, y3 = nums[i:i + 6]
                p0 = np.array(cur[-1], float)
                p1 = np.array([x1, y1]); p2 = np.array([x2, y2]); p3 = np.array([x3, y3])
                for s in range(1, samples + 1):
                    t = s / float(samples)
                    mt = 1 - t
                    pt = (mt ** 3) * p0 + 3 * (mt ** 2) * t * p1 + 3 * mt * (t ** 2) * p2 + (t ** 3) * p3
                    cur.append((float(pt[0]), float(pt[1])))
        # Z 忽略：子路径本身按闭合处理
    return lines


def _dedupe(pts, eps=0.35):
    out = [pts[0]]
    for p in pts[1:]:
        if abs(p[0] - out[-1][0]) > eps or abs(p[1] - out[-1][1]) > eps:
            out.append(p)
    if len(out) > 3 and abs(out[0][0] - out[-1][0]) < eps and abs(out[0][1] - out[-1][1]) < eps:
        out.pop()
    return out


def smooth_closed(pts, iters=2, lam=0.5, cos_thr=0.30):
    """保拐角平滑：转角尖的点不动，其余点往邻居中点挪。"""
    p = np.array(pts, float)
    n = len(p)
    if n < 6:
        return p
    corner = np.zeros(n, bool)
    for i in range(n):
        a = p[i] - p[i - 1]
        b = p[(i + 1) % n] - p[i]
        na, nb = np.linalg.norm(a), np.linalg.norm(b)
        if na < 1e-9 or nb < 1e-9:
            corner[i] = True
        else:
            corner[i] = float(np.dot(a, b) / (na * nb)) < cos_thr
    for _ in range(iters):
        nxt = p.copy()
        prev = p[np.arange(n) - 1]
        nxt_ = p[(np.arange(n) + 1) % n]
        mid = (prev + nxt_) / 2.0
        move = ~corner
        nxt[move] = p[move] * (1 - lam) + mid[move] * lam
        p = nxt
    return p


def fmt(v):
    s = "%.1f" % v
    return s[:-2] if s.endswith(".0") else s


def smooth_svg(src, dst, iters=2, lam=0.5, cos_thr=0.30, samples=3, seal=0.0):
    txt = Path(src).read_text(encoding="utf-8", errors="ignore")

    def repl(m):
        head, d, tail = m.group(1), m.group(2), m.group(3)
        lines = parse_path(d, samples)
        parts = []
        for pts in lines:
            pts = _dedupe(pts)
            if len(pts) < 4:
                continue
            p = smooth_closed(pts, iters, lam, cos_thr)
            seg = ["M%s %s" % (fmt(p[0][0]), fmt(p[0][1]))]
            seg += ["L%s %s" % (fmt(x), fmt(y)) for x, y in p[1:]]
            seg.append("Z")
            parts.append("".join(seg))
        if not parts:
            return m.group(0)
        return '%s%s%s' % (head, " ".join(parts), tail)

    txt2 = re.sub(r'(<path[^>]*\bd=")([^"]+)("[^>]*>)', repl, txt)
    if seal and seal > 0:
        # 平滑会让相邻色块各缩一点点，交界处可能露出发丝白缝；
        # 给每个色块描一圈「自己颜色」的细边，把缝盖住（同色描边看不出来，只填缝）
        def add_stroke(m):
            tag = m.group(0)
            if "stroke=" in tag:
                return tag
            fill = re.search(r'fill="(#[0-9a-fA-F]{3,6})"', tag)
            if not fill:
                return tag
            return tag[:-2] + ' stroke="%s" stroke-width="%.2f" stroke-linejoin="round"/>' % (
                fill.group(1), seal)

        txt2 = re.sub(r'<path[^>]*/>', add_stroke, txt2)
    Path(dst).write_text(txt2, encoding="utf-8", newline="\n")
    print("saved", dst, "%.1fMB" % (len(txt2.encode("utf-8")) / 1048576.0))


if __name__ == "__main__":
    smooth_svg(sys.argv[1], sys.argv[2],
               iters=int(sys.argv[3]) if len(sys.argv) > 3 else 2,
               lam=float(sys.argv[4]) if len(sys.argv) > 4 else 0.5)
