# -*- coding: utf-8 -*-
"""把 SVG path 里的短三次贝塞尔段合并拟合成长圆弧（A 命令）。

不改颜色、不改色块数量，只改「边缘用什么画法表达」。
复用 geom_trace._try_arc 的圆拟合；它只接受采样点列，所以这里先把 C 段采样。

参数说明：
  tol（0.8）：允许采样点偏离理想圆的最大像素数。
      调大→更多曲线被改成圆弧（更顺滑，但可能和原边缘有偏差）；
      调小→更保守（边缘更贴原图，但圆弧少）。定 0.8 因为这是肉眼基本看不出的偏差。
  min_chord（4）：短于这个长度的段不尝试圆弧。
      调大→只改长弧，短细节保持原样；调小→短段也改，可能把直角误当圆弧。
"""
import re
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, r"F:/DSH-Work/workspace/img2svg")
import geom_trace

CMD_RE = re.compile(r"([MmLlHhVvCcSsQqTtAaZz])([^MmLlHhVvCcSsQqTtAaZz]*)")
NUM_RE = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?")


def _nums(s):
    return [float(x) for x in NUM_RE.findall(s)]


def _fmt(v):
    return "%g" % round(float(v), 2)


def _bezier(p0, c1, c2, p3, n=9):
    t = np.linspace(0.0, 1.0, n)[:, None]
    a, b, c, d = map(lambda p: np.asarray(p, np.float64), (p0, c1, c2, p3))
    return ((1 - t) ** 3 * a + 3 * (1 - t) ** 2 * t * b
            + 3 * (1 - t) * t ** 2 * c + t ** 3 * d)


def arcify_d(d, tol=0.8, min_chord=4.0):
    toks = [(m.group(1), _nums(m.group(2))) for m in CMD_RE.finditer(d)]
    out = []
    cur = (0.0, 0.0)
    i, n = 0, len(toks)
    n_arc, n_seg = 0, 0
    while i < n:
        cmd, vals = toks[i]
        if cmd == "C" and len(vals) % 6 == 0:
            j, segs = i, []
            while j < n and toks[j][0] == "C" and len(toks[j][1]) % 6 == 0:
                v = toks[j][1]
                for k in range(0, len(v), 6):
                    segs.append(((v[k], v[k + 1]), (v[k + 2], v[k + 3]),
                                 (v[k + 4], v[k + 5])))
                j += 1
            P = [np.asarray(cur, np.float64)]
            start = cur
            for c1, c2, p3 in segs:
                pts = _bezier(start, c1, c2, p3)
                P.extend(pts[1:])
                start = tuple(p3)
            P = np.asarray(P)
            n_seg += len(segs)
            arc = geom_trace._try_arc(P, tol, min_chord=min_chord)
            if arc:
                out.append(arc)
                cur = tuple(P[-1])
                n_arc += 1
            else:
                for c1, c2, p3 in segs:
                    out.append("C " + " ".join(_fmt(x) for x in (*c1, *c2, *p3)))
                cur = start
            i = j
            continue
        # 其余命令原样写出；维护当前点供下一段 C 采样用
        if vals:
            out.append(cmd + " " + " ".join(_fmt(x) for x in vals))
            if cmd in ("M", "L", "T") and len(vals) >= 2:
                cur = (vals[-2], vals[-1])
            elif cmd == "H" and vals:
                cur = (vals[-1], cur[1])
            elif cmd == "V" and vals:
                cur = (cur[0], vals[-1])
        else:
            out.append(cmd)
        i += 1
    return " ".join(out), n_arc, n_seg


def arcify_svg(text, tol=0.8, min_chord=4.0):
    """只改 <path d="...">，其余（fill、viewBox、metadata）原样保留。"""
    pat = re.compile(r'(<path\b[^>]*?\bd=")([^"]*)(")', re.S)
    total_arc = total_seg = total_path = 0

    def repl(m):
        nonlocal total_arc, total_seg, total_path
        new_d, na, ns = arcify_d(m.group(2), tol, min_chord)
        total_arc += na
        total_seg += ns
        if na:
            total_path += 1
        return m.group(1) + new_d + m.group(3)

    return pat.sub(repl, text), total_arc, total_seg, total_path


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--tol", type=float, default=0.8)
    ap.add_argument("--min-chord", type=float, default=4.0)
    a = ap.parse_args()
    txt = Path(a.src).read_text(encoding="utf-8")
    new, na, ns, npth = arcify_svg(txt, a.tol, a.min_chord)
    Path(a.dst).write_text(new, encoding="utf-8")
    print(f"圆弧化：{ns} 段贝塞尔 → {na} 条圆弧，涉及 {npth} 条 path（tol={a.tol}）")
