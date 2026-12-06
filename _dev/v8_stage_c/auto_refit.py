# -*- coding: utf-8 -*-
"""按轮廓大小自动选圆弧强度：大色块做圆弧，小轮廓（五官/发丝）原样保留。

核心思路（阶段 C 库洛五官被磨平的解法）：
  圆弧重拟合的 smooth/tol 对「大色块」是顺滑，对「五官这种小轮廓」就是磨平。
  同一张图里两者并存，所以不能按图一刀切，要按每个子轮廓的面积分档：
    - 大轮廓（面积 >= BIG_AREA）：激进拟合，补回长圆弧；
    - 小轮廓（面积 <  BIG_AREA）：保留 vtracer 原始 d，一个命令都不改。
  这样 P5 的大色块照旧变顺滑，库洛的五官（本就是小轮廓）原封不动。

参数说明：
  --big-area：分档面积（px^2）。调大→更多轮廓被判为「小」而保留原样，五官更稳但圆弧更少；
              调小→更多轮廓做圆弧，更顺滑但可能磨到五官。默认 800。
  --small-mode：小轮廓处理方式 keep=原样保留 / soft=保守拟合。默认 keep（最稳）。
"""
import argparse
import math
import re
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, r"F:/DSH-Work/workspace/img2svg")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import geom_trace as gt
from refit import subpaths, _bezier

CMD_RE = re.compile(r'(<path\b[^>]*?\bd=")([^"]*)(")', re.S)

# ---- 按图自动选强度档 ---------------------------------------------------- #
# 复用项目已有的纹理分数判据（linefirst.auto_bands）：
#   平坦区里颜色花样多 → 纹理图（库洛这类）→ 保护档：更少轮廓参与圆弧、拟合更保守
#   花样少 → 平涂图（P5 这类）→ 顺滑档：更多大色块做圆弧
# 实测：P5 分数 0.0146、库洛 0.0434，判据线 0.020。
TEXTURE_THR = 0.020
PROFILE_SMOOTH = dict(big_area=800.0, tol=2.0, smooth=1.2, corner=70.0,
                      name="平涂顺滑档")
PROFILE_PROTECT = dict(big_area=1200.0, tol=1.2, smooth=0.8, corner=78.0,
                       name="纹理保护档")


def texture_score(rgb):
    """平坦区里不同颜色花样的比例，越大说明越像纹理图。约 0.3 秒。"""
    import cv2
    sys.path.insert(0, r"F:/DSH-Work/workspace/img2svg")
    from linefirst import _oklab_w
    h, w = rgb.shape[:2]
    sw = 640
    sh = max(1, int(round(h * sw / float(w))))
    small = cv2.resize(rgb, (sw, sh), interpolation=cv2.INTER_AREA)
    q = small.astype(np.uint16) >> 3
    code = ((q[:, :, 0].astype(np.int32) << 10)
            | (q[:, :, 1].astype(np.int32) << 5) | q[:, :, 2])
    lab = _oklab_w(small)
    L = lab[:, 0].reshape(sh, sw).astype(np.float32)
    gx = cv2.Sobel(L, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(L, cv2.CV_32F, 0, 1, ksize=3)
    g = np.hypot(gx, gy)
    flat = g < 0.15
    nf = int(flat.sum())
    return float(len(np.unique(code[flat]))) / max(nf, 1) if nf else 0.0


def select_profile(image_path):
    """读原图（兼容中文路径），返回 (档位字典, 纹理分数)。异常回退顺滑档。"""
    try:
        import cv2
        bgr = cv2.imdecode(np.fromfile(str(image_path), dtype=np.uint8), cv2.IMREAD_COLOR)
        if bgr is None:
            raise ValueError("无法读取图片")
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        score = texture_score(rgb)
        prof = dict(PROFILE_PROTECT if score >= TEXTURE_THR else PROFILE_SMOOTH)
        prof["score"] = score
        return prof, score
    except Exception as e:
        prof = dict(PROFILE_SMOOTH)
        prof["score"] = 0.0
        prof["note"] = "自动判据异常(%s)，回退平涂档" % e
        return prof, 0.0


def poly_area(P):
    P = np.asarray(P, np.float64)
    return 0.5 * abs(float(np.dot(P[:-1, 0], P[1:, 1]) - np.dot(P[:-1, 1], P[1:, 0])))


def split_subpaths_with_raw(d):
    """把 d 拆成 [(点列, 原始命令串), ...]，遇到新 M 切开。"""
    cmd_re = re.compile(r"([MmLlHhVvCcSsQqTtAaZz])([^MmLlHhVvCcSsQqTtAaZz]*)")
    num_re = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?")
    out = []
    cur, pts, buf = None, [], []
    for m in cmd_re.finditer(d):
        cmd, v = m.group(1), [float(x) for x in num_re.findall(m.group(2))]
        if cmd in ("M", "m"):
            if cur is not None and len(pts) >= 3:
                out.append((np.asarray(pts, np.float64), " ".join(buf).strip()))
            cur = (v[0], v[1]) if len(v) >= 2 else (0.0, 0.0)
            pts = [cur]
            buf = [m.group(0)]
        else:
            buf.append(m.group(0))  # 所有后续命令都要留，否则色块会变空
            if cmd in ("L", "l") and len(v) >= 2:
                cur = (v[-2], v[-1]); pts.append(cur)
            elif cmd in ("C", "c") and len(v) >= 6:
                for k in range(0, len(v), 6):
                    c1, c2, p3 = (v[k], v[k + 1]), (v[k + 2], v[k + 3]), (v[k + 4], v[k + 5])
                    seg = _bezier(cur, c1, c2, p3)
                    pts.extend(seg[1:])
                    cur = tuple(p3)
            elif cmd in ("H", "V", "h", "v") and v:
                cur = (v[-1], cur[1]) if cmd in ("H", "h") else (cur[0], v[-1])
                pts.append(cur)
    if cur is not None and len(pts) >= 3:
        out.append((np.asarray(pts, np.float64), " ".join(buf).strip()))
    return out


def auto_refit_svg(text, big_area=800.0, small_mode="keep",
                   tol=2.0, smooth=1.2, corner=70.0,
                   small_tol=0.8, small_smooth=0.0, small_corner=88.0,
                   min_area=1.0, min_len=1.0):
    stats = {"paths": 0, "big": 0, "small": 0, "arcs": 0, "kept_raw": 0}

    def repl(m):
        d = m.group(2)
        parts = split_subpaths_with_raw(d)
        if not parts:
            return m.group(0)
        stats["paths"] += 1
        newsubs = []
        for P, raw in parts:
            a = poly_area(P)
            if a < big_area:
                stats["small"] += 1
                if small_mode == "keep":
                    newsubs.append(raw)
                    stats["kept_raw"] += 1
                    continue
                t, s, c = small_tol, small_smooth, small_corner
            else:
                stats["big"] += 1
                t, s, c = tol, smooth, corner
            try:
                nd = gt._fit_closed(P, t, c, s, min_area=min_area, min_len=min_len)
            except Exception:
                nd = ""
            if nd:
                newsubs.append(nd)
                stats["arcs"] += nd.count(" A ")
            else:
                newsubs.append(raw)
        return m.group(1) + " ".join(newsubs) + m.group(3)

    return CMD_RE.sub(repl, text), stats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src"); ap.add_argument("dst")
    ap.add_argument("--image", help="原图路径：给了就按图自动选强度档，命令行参数只作覆盖")
    ap.add_argument("--big-area", type=float, default=None)
    ap.add_argument("--small-mode", choices=("keep", "soft"), default="keep")
    ap.add_argument("--tol", type=float, default=None)
    ap.add_argument("--smooth", type=float, default=None)
    ap.add_argument("--corner", type=float, default=None)
    ap.add_argument("--small-tol", type=float, default=0.8)
    ap.add_argument("--small-smooth", type=float, default=0.0)
    ap.add_argument("--small-corner", type=float, default=88.0)
    ap.add_argument("--min-area", type=float, default=1.0)
    ap.add_argument("--min-len", type=float, default=1.0)
    a = ap.parse_args()

    # 按图自动选档：显式命令行参数优先，否则用自动档
    prof = None
    if a.image:
        prof, score = select_profile(a.image)
        print(f"按图判据：纹理分数 {score:.4f}（判据线 {TEXTURE_THR}）→ {prof['name']}")
    def pick(v, key, fallback):
        return v if v is not None else (prof[key] if prof else fallback)
    big_area = pick(a.big_area, "big_area", 800.0)
    tol = pick(a.tol, "tol", 2.0)
    smooth = pick(a.smooth, "smooth", 1.2)
    corner = pick(a.corner, "corner", 70.0)

    txt = Path(a.src).read_text(encoding="utf-8")
    new, st = auto_refit_svg(txt, big_area, a.small_mode, tol, smooth, corner,
                             a.small_tol, a.small_smooth, a.small_corner,
                             a.min_area, a.min_len)
    Path(a.dst).write_text(new, encoding="utf-8")
    print(f"自动分档(big_area={big_area:g}, tol={tol:g}, smooth={smooth:g}, corner={corner:g})："
          f"{st['paths']} path，大轮廓 {st['big']}（圆弧 {st['arcs']}），"
          f"小轮廓 {st['small']}（原样保留 {st['kept_raw']}）")


if __name__ == "__main__":
    main()
