# -*- coding: utf-8 -*-
"""v8.0.0 重写引擎：追平嘻嘻宝画质（阶段 A/B/C 验证成果的正式整合）。

一条龙流程（全部默认开启，无需设置）：
  1) 按图自动选色数（平涂快 / 纹理清楚）——linefirst.auto_bands
  2) 关掉「开阔区模糊」的干净分色（阶段 B：这是 1px 噪点的真正源头）
  3) vtracer 描摹出全部色块，位置一个不动
  4) 按轮廓大小自动分档做圆弧重拟合（阶段 C 补遗）：
       - 大轮廓 → 顺滑/保护档圆弧
       - 小轮廓（五官、发丝尖）→ 原样保留，绝不磨掉
     全局强度按纹理分数自动选（平涂顺滑档 / 纹理保护档）
  5) 叠彩色细笔画层（CNN 提线，原图上色）
  6) 拼装 + XML 自检

对外入口：
  trace(src, dst, progress=None, emit_line=True) -> dict
  CLI：python v8_engine.py 输入图 输出.svg [--no-line]

设计原则（用户明确）：
  - 唯一目标＝画质四条：色块清晰 / 边界清晰 / 边缘不毛糙 / 无异常黑白点。
  - 输出仍是分层纯色块 SVG，给 3D 打印叠色；不塞位图底图。
  - 不开「开阔区模糊」、不加强制深色线带、不限死色数。
  - 主程序 linefirst / core 一个字不改，本模块是并行的新引擎。

依赖：numpy / cv2 / PIL / scipy / onnxruntime / vtracer / geom_trace / models/*.onnx。
所有内部函数直接复用主程序 linefirst.py 与 core.py，避免重复实现导致行为漂移。
"""
import io
import os
import re
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(_ROOT))

import cv2
import core
import geom_trace as gt
import linefirst as lf

# --------------------------------------------------------------------------- #
# 自动选档常量（阶段 C 补遗实测标定）
# --------------------------------------------------------------------------- #
TEXTURE_THR = 0.020          # 纹理判据线，与 linefirst.auto_bands 同一条
PROFILE_SMOOTH = dict(big_area=800.0, tol=2.0, smooth=1.2, corner=70.0,
                      name="平涂顺滑档")
PROFILE_PROTECT = dict(big_area=1200.0, tol=1.2, smooth=0.8, corner=78.0,
                       name="纹理保护档")
# 阶段 B 标定的干净分色配置：关模糊是核心，其余沿用项目默认值
CLEAN_CFG = dict(vote=3.0, blur=0.0, speck=48, merge=0.040, median=3)
# 笔画层参数（阶段 C 定标）
LINE_WIDTH = 1.2
LINE_HIGH = 0.16
LINE_MIN_LEN = 10.0
LINE_GROUPS = 48


# --------------------------------------------------------------------------- #
# 分色（阶段 B 干净色板，自包含实现，不依赖 _dev/ablate.py）
# --------------------------------------------------------------------------- #
def posterize_clean(rgb, bands, detail, progress=None):
    """复用主程序内部件的「无开阔区模糊」分色。返回 labels。"""
    h, w = rgb.shape[:2]
    lab_w = lf._oklab_w(rgb)
    edges = lf._edge_strength(lab_w, (h, w)) > lf.EDGE_THR
    cen = lf._fit_palette(lab_w, bands)
    if detail and edges.any():
        cd = lf._fit_palette(lab_w, detail, mask=edges)
        if cd is not None:
            cen = np.concatenate([cen, cd], 0)
    raw = lf._assign(lab_w, cen).reshape(h, w)
    if CLEAN_CFG["vote"] > 0:
        labels = lf._soft_vote(raw, CLEAN_CFG["vote"])
    else:
        labels = raw.copy()
    if CLEAN_CFG["speck"] > 0:
        labels = lf._merge_specks(labels, lab_w, CLEAN_CFG["speck"], lf.SPECK_KEEP_DE)
    if CLEAN_CFG["merge"] > 0:
        labels = lf._merge_close_classes(labels, lab_w, CLEAN_CFG["merge"], lf.MERGE_SPAN)
    if CLEAN_CFG["median"] > 0:
        u8 = labels.astype(np.uint8)
        for _ in range(CLEAN_CFG["median"]):
            u8 = cv2.medianBlur(u8, 3)
        labels = u8.astype(labels.dtype)
    return labels


def make_palette(labels, rgb):
    """每档颜色取原图该档像素的截尾中位数（与 linefirst.posterize 一致）。"""
    n = int(labels.max()) + 1
    flat_l, flat_s = labels.ravel(), rgb.reshape(-1, 3)
    order = np.argsort(flat_l, kind="stable")
    sl, ss = flat_l[order], flat_s[order]
    b = np.searchsorted(sl, np.arange(n + 1))
    pal = np.zeros((n, 3), np.uint8)
    for c in np.unique(labels):
        seg = ss[b[c]:b[c + 1]]
        if not len(seg):
            continue
        med = np.median(seg, 0)
        if len(seg) >= 64:
            d = np.abs(seg.astype(np.float32) - med).sum(1)
            keep = d <= np.percentile(d, 60)
            if keep.sum() >= 16:
                med = np.median(seg[keep], 0)
        pal[c] = med
    return pal


# --------------------------------------------------------------------------- #
# 自动选圆弧强度（阶段 C 补遗，自包含）
# --------------------------------------------------------------------------- #
CMD_RE = re.compile(r'(<path\b[^>]*?\bd=")([^"]*)(")', re.S)
CMD_TOKEN_RE = re.compile(r"([MmLlHhVvCcSsQqTtAaZz])([^MmLlHhVvCcSsQqTtAaZz]*)")
NUM_RE = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?")


def _nums(s):
    return [float(x) for x in NUM_RE.findall(s)]


def _bezier(p0, c1, c2, p3, n=7):
    t = np.linspace(0.0, 1.0, n)[:, None]
    a, b, c, d = map(lambda p: np.asarray(p, np.float64), (p0, c1, c2, p3))
    return ((1 - t) ** 3 * a + 3 * (1 - t) ** 2 * t * b
            + 3 * (1 - t) * t ** 2 * c + t ** 3 * d)


def split_subpaths_with_raw(d):
    """把 d 拆成 [(点列, 原始命令串), ...]，遇到新 M 切开。
    点列用于算面积（贝塞尔要采样，否则低估），原始串用于「小轮廓原样保留」。"""
    out = []
    cur, pts, buf = None, [], []
    for m in CMD_TOKEN_RE.finditer(d):
        cmd, v = m.group(1), _nums(m.group(2))
        if cmd in ("M", "m"):
            if cur is not None and len(pts) >= 3:
                out.append((np.asarray(pts, np.float64), " ".join(buf).strip()))
            cur = (v[0], v[1]) if len(v) >= 2 else (0.0, 0.0)
            pts = [cur]
            buf = [m.group(0)]
        else:
            buf.append(m.group(0))   # 所有后续命令都要留，否则色块会变空
            if cmd in ("L", "l") and len(v) >= 2:
                cur = (v[-2], v[-1]); pts.append(cur)
            elif cmd in ("C", "c") and len(v) >= 6:
                for k in range(0, len(v), 6):
                    c1, c2, p3 = (v[k], v[k+1]), (v[k+2], v[k+3]), (v[k+4], v[k+5])
                    seg = _bezier(cur, c1, c2, p3)
                    pts.extend(seg[1:])
                    cur = tuple(p3)
            elif cmd in ("H", "V", "h", "v") and v:
                cur = (v[-1], cur[1]) if cmd in ("H", "h") else (cur[0], v[-1])
                pts.append(cur)
    if cur is not None and len(pts) >= 3:
        out.append((np.asarray(pts, np.float64), " ".join(buf).strip()))
    return out


def _poly_area(P):
    P = np.asarray(P, np.float64)
    return 0.5 * abs(float(np.dot(P[:-1, 0], P[1:, 1]) - np.dot(P[:-1, 1], P[1:, 0])))


def select_profile(rgb):
    """按图纹理分数自动选档。复用 linefirst.auto_bands 的判据口径。"""
    try:
        h, w = rgb.shape[:2]
        sw = 640
        sh = max(1, int(round(h * sw / float(w))))
        small = cv2.resize(rgb, (sw, sh), interpolation=cv2.INTER_AREA)
        q = small.astype(np.uint16) >> 3
        code = ((q[:, :, 0].astype(np.int32) << 10)
                | (q[:, :, 1].astype(np.int32) << 5) | q[:, :, 2])
        lab = lf._oklab_w(small)
        L = lab[:, 0].reshape(sh, sw).astype(np.float32)
        gx = cv2.Sobel(L, cv2.CV_32F, 1, 0, ksize=3)
        gy = cv2.Sobel(L, cv2.CV_32F, 0, 1, ksize=3)
        g = np.hypot(gx, gy)
        flat = g < 0.15
        nf = int(flat.sum())
        score = float(len(np.unique(code[flat]))) / max(nf, 1) if nf else 0.0
    except Exception:
        score = 0.0
    prof = dict(PROFILE_PROTECT if score >= TEXTURE_THR else PROFILE_SMOOTH)
    prof["score"] = score
    return prof


def refit_arcs(svg_text, prof):
    """按轮廓大小分档重拟合：大轮廓做圆弧，小轮廓原样保留。返回 (新文本, 统计)。"""
    st = {"paths": 0, "big": 0, "small": 0, "arcs": 0, "kept_raw": 0}
    big_area, tol, smooth, corner = (prof["big_area"], prof["tol"],
                                     prof["smooth"], prof["corner"])

    def repl(m):
        parts = split_subpaths_with_raw(m.group(2))
        if not parts:
            return m.group(0)
        st["paths"] += 1
        newsubs = []
        for P, raw in parts:
            if _poly_area(P) < big_area:
                st["small"] += 1
                st["kept_raw"] += 1
                newsubs.append(raw)          # 五官/发丝尖：一个命令都不改
                continue
            st["big"] += 1
            try:
                nd = gt._fit_closed(P, tol, corner, smooth, min_area=1.0, min_len=1.0)
            except Exception:
                nd = ""
            if nd:
                newsubs.append(nd)
                st["arcs"] += nd.count(" A ")
            else:
                newsubs.append(raw)
        return m.group(1) + " ".join(newsubs) + m.group(3)

    return CMD_RE.sub(repl, svg_text), st


def _boundary_mask(fill):
    k = np.ones((3, 3), np.uint8)
    dil = cv2.dilate(fill, k)
    ero = cv2.erode(fill, k)
    b = (np.abs(dil.astype(np.int16) - ero.astype(np.int16)).sum(2) > 0)
    return cv2.dilate(b.astype(np.uint8), k).astype(bool)


# --------------------------------------------------------------------------- #
# 主入口
# --------------------------------------------------------------------------- #
def trace(src, dst, progress=None, emit_line=True):
    t0 = time.time()

    def step(msg):
        if progress:
            try:
                progress(msg)
            except Exception as exc:
                if type(exc).__name__ == "ConversionCancelled":
                    raise
                pass

    from PIL import Image as _I

    step("v8 引擎：读入图片…")
    rgb = lf._load_rgb(src)
    oh, ow = rgb.shape[:2]
    ww = min(int(ow), int(lf.MAX_WORK_W))
    if ow > ww:
        work = cv2.resize(rgb, (ww, max(1, int(round(oh * ww / ow)))),
                          interpolation=cv2.INTER_AREA)
    else:
        work = rgb
    h, w = work.shape[:2]

    # 1) 自动选色数 + 按图选圆弧档
    bands, detail, bands_score, why = lf.auto_bands(work)
    prof = select_profile(work)
    step("按图选色数：" + why)
    step("按图选圆弧强度：%s（纹理分数 %.4f）" % (prof["name"], prof["score"]))

    # 2) 干净分色（关开阔区模糊）
    step("干净分色（关闭开阔区模糊）…")
    labels = posterize_clean(work, bands, detail, progress=step)
    pal = make_palette(labels, work)
    fill = pal[labels]
    n_used = int(labels.max()) + 1

    # 3) vtracer 描摹
    step("描摹 %d 种色阶…" % n_used)
    tmp = tempfile.mkdtemp(prefix="v8engine_")
    png = os.path.join(tmp, "fill.png")
    raw = os.path.join(tmp, "fill.svg")
    try:
        _I.fromarray(fill).save(png, "PNG", compress_level=1)
        kw = core._ref_kwargs(core.Settings(mode=core.MODE_REF))
        core._vtrace(png, raw, **kw)
        svg = io.open(raw, encoding="utf-8").read()
    finally:
        for p in (png, raw):
            try:
                if os.path.isfile(p):
                    os.remove(p)
            except OSError:
                pass
        try:
            os.rmdir(tmp)
        except OSError:
            pass
    svg, _nsnap = lf._snap_palette(svg, pal)
    svg = core._set_root(svg, w, h, ow / float(w), "v8 flat artwork")
    svg = svg.replace("<svg ", '<svg data-engine="v8" ', 1)

    # 4) 圆弧重拟合（按轮廓大小 + 按图强度）
    step("圆弧重拟合（大色块改弧、小轮廓保留）…")
    svg, rst = refit_arcs(svg, prof)
    step("圆弧：大轮廓 %d 条改出 %d 段弧，小轮廓 %d 条原样保留"
         % (rst["big"], rst["arcs"], rst["small"]))

    # 5) 彩色细笔画层（可选）
    nline = 0
    if emit_line:
        step("叠加彩色细笔画…")
        try:
            import linenet_line as ln
            if ln.available():
                lab_w = lf._oklab_w(work)
                mask = ln.line_mask(work, high=LINE_HIGH)
                boundary = _boundary_mask(fill)
                seg, nline, _ng = lf.colored_line_svg(
                    work, mask, stroke_width=LINE_WIDTH, n_groups=LINE_GROUPS,
                    min_len=LINE_MIN_LEN, eps=0.7, boundary=boundary)
                if seg:
                    cut = svg.rfind("</svg>")
                    svg = svg[:cut] + seg + svg[cut:]
                    step("笔画：%d 条线" % nline)
        except Exception as exc:
            step("笔画层跳过（%s），不影响色块" % type(exc).__name__)

    # 6) XML 自检后写盘
    try:
        import xml.etree.ElementTree as _ET
        _ET.fromstring(svg)
    except Exception:
        raise RuntimeError("v8 引擎输出 XML 非法，拒绝写盘")
    with io.open(dst, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(svg)

    fills = set(re.findall(r'fill="(#[0-9a-fA-F]{6})"', svg))
    return dict(mode="v8", src=src, dst=dst,
                colors=len(fills), paths=svg.count("<path"),
                regions=n_used, bands=bands, bands_score=round(float(bands_score), 4),
                profile=prof["name"], texture_score=round(float(prof["score"]), 4),
                big_contours=rst["big"], small_kept=rst["small"], arcs=rst["arcs"],
                line_paths=nline,
                bytes=os.path.getsize(dst), seconds=round(time.time() - t0, 1))


def main():
    import argparse
    ap = argparse.ArgumentParser(description="v8 重写引擎：追平嘻嘻宝画质")
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--no-line", action="store_true", help="不叠彩色细笔画层")
    a = ap.parse_args()
    r = trace(a.src, a.dst, emit_line=not a.no_line)
    print("%s → %s" % (a.src, a.dst))
    print("档位=%s 色数=%d 路径=%d 圆弧=%d 笔画=%d 大小=%.2fMB 耗时=%.1fs"
          % (r["profile"], r["colors"], r["paths"], r["arcs"],
             r["line_paths"], r["bytes"] / 1048576.0, r["seconds"]))


if __name__ == "__main__":
    main()
