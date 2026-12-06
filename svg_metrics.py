# -*- coding: utf-8 -*-
"""SVG 画质度量：渲染 → SSIM / PSNR / 平均色差。

为什么需要
----------
之前所有参数调整都靠「人眼看 4× 放大截图」：改一个值、渲染一次、截图、肉眼比。
一轮几分钟，而且不同人看同一张图能得出相反结论。

本模块把这件事变成数字：一张原图 + 一份 SVG → 三个指标。

三个指标各自回答什么
--------------------
``SSIM``  结构相似度（0..1）。看的是「形状还在不在」。色块糊掉、线条断掉会明显掉。
``PSNR``  峰值信噪比（dB）。看的是「像素差多少」。对整体偏色敏感。
``dE``    CIELAB 平均色差。看的是「颜色准不准」。项目一直用这个口径。

为什么三个都要
--------------
实测经验：SSIM 高但 dE 差 = 形状对但颜色偏；dE 低但 SSIM 低 = 颜色对但结构乱。
只看一个会误判。

渲染怎么做
----------
用 Edge 老 headless（``--headless``，不是 ``--headless=new``，后者不出图）。
**先把 SVG 的 width/height 改成目标尺寸再截图**——否则浏览器按 width 属性渲染、
窗口按 viewBox 裁切，得到的图和预期尺寸不一致（这个坑踩过）。

纯 numpy，不依赖 scipy / skimage。
"""
from __future__ import annotations

import os
import re
import subprocess
import tempfile

import numpy as np

EDGE_CANDIDATES = (
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
)


def _browser() -> str | None:
    for p in EDGE_CANDIDATES:
        if os.path.isfile(p):
            return p
    return None


# ---------------------------------------------------------------- 渲染


def _rewrite_size(svg_text: str, width: int, height: int) -> str:
    """把根节点的 width/height 改成指定像素，viewBox 保持原样。

    必须做这一步：浏览器按 width/height 渲染，若它与 viewBox 不一致，
    截图得到的尺寸就不是我们要的（会被裁切或带留白）。
    """
    m = re.search(r"<svg\b[^>]*>", svg_text, re.S)
    if not m:
        return svg_text
    head = m.group(0)
    new = head
    if re.search(r'\bwidth="[^"]*"', new):
        new = re.sub(r'\bwidth="[^"]*"', 'width="%d"' % width, new, count=1)
    else:
        new = new.replace("<svg", '<svg width="%d"' % width, 1)
    if re.search(r'\bheight="[^"]*"', new):
        new = re.sub(r'\bheight="[^"]*"', 'height="%d"' % height, new, count=1)
    else:
        new = new.replace("<svg", '<svg height="%d"' % height, 1)
    return svg_text.replace(head, new, 1)


def render_svg(svg: str | os.PathLike, width: int, height: int,
               timeout: int = 120) -> np.ndarray | None:
    """把 SVG 渲染成 (H, W, 3) uint8。失败返回 None。"""
    exe = _browser()
    if exe is None:
        return None
    if os.path.isfile(str(svg)):
        text = open(str(svg), encoding="utf-8", errors="ignore").read()
    else:
        text = str(svg)
    text = _rewrite_size(text, width, height)

    tmp = tempfile.mkdtemp(prefix="metric_")
    page = os.path.join(tmp, "a.svg")
    shot = os.path.join(tmp, "a.png")
    try:
        with open(page, "w", encoding="utf-8") as f:
            f.write(text)
        cmd = [exe, "--headless", "--disable-gpu", "--hide-scrollbars",
               "--force-device-scale-factor=1",
               "--window-size=%d,%d" % (width, height),
               "--screenshot=" + shot,
               "file:///" + page.replace("\\", "/")]
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=timeout)
        if not os.path.isfile(shot):
            return None
        from PIL import Image
        im = Image.open(shot).convert("RGB")
        if im.size != (width, height):
            im = im.resize((width, height), Image.LANCZOS)
        return np.asarray(im)
    except Exception:
        return None
    finally:
        for p in (page, shot):
            try:
                os.remove(p)
            except OSError:
                pass
        try:
            os.rmdir(tmp)
        except OSError:
            pass


# ---------------------------------------------------------------- 指标


def _box_mean(a: np.ndarray, r: int) -> np.ndarray:
    """O(N) 盒均值滤波（积分图），边界按 reflect 处理。

    比高斯窗快一个量级，SSIM 对窗形状不敏感（Wang 2004 原文用 11×11 高斯，
    盒窗在自然图像上差异 < 0.005）。
    """
    pad = np.pad(a, r, mode="reflect")
    ii = pad.cumsum(0).cumsum(1)
    ii = np.pad(ii, ((1, 0), (1, 0)))          # 左上角补 0 便于做差
    k = 2 * r + 1
    s = (ii[k:, k:] - ii[:-k, k:] - ii[k:, :-k] + ii[:-k, :-k])
    return s / float(k * k)


def ssim(a: np.ndarray, b: np.ndarray, r: int = 4) -> float:
    """结构相似度 0..1（多通道取均值）。"""
    x = a.astype(np.float64)
    y = b.astype(np.float64)
    if x.shape != y.shape:
        return 0.0
    C1 = (0.01 * 255) ** 2
    C2 = (0.03 * 255) ** 2
    vals = []
    for c in range(3):
        xc, yc = x[..., c], y[..., c]
        mx, my = _box_mean(xc, r), _box_mean(yc, r)
        mxx, myy, mxy = _box_mean(xc * xc, r), _box_mean(yc * yc, r), _box_mean(xc * yc, r)
        vx = mxx - mx * mx
        vy = myy - my * my
        cxy = mxy - mx * my
        num = (2 * mx * my + C1) * (2 * cxy + C2)
        den = (mx * mx + my * my + C1) * (vx + vy + C2)
        vals.append(float(np.mean(num / np.maximum(den, 1e-12))))
    return float(np.mean(vals))


def psnr(a: np.ndarray, b: np.ndarray) -> float:
    """峰值信噪比（dB）。完全一致返回 float('inf')。"""
    x = a.astype(np.float64)
    y = b.astype(np.float64)
    mse = float(np.mean((x - y) ** 2))
    if mse <= 1e-12:
        return float("inf")
    return float(10.0 * np.log10(255.0 * 255.0 / mse))


def delta_e(a: np.ndarray, b: np.ndarray) -> float:
    """CIELAB 平均色差（项目一直用的口径）。"""
    try:
        import cv2
    except Exception:
        return float("nan")
    la = cv2.cvtColor(a.astype(np.uint8), cv2.COLOR_RGB2LAB).astype(np.float32)
    lb = cv2.cvtColor(b.astype(np.uint8), cv2.COLOR_RGB2LAB).astype(np.float32)
    return float(np.sqrt(((la - lb) ** 2).sum(2)).mean())


def edge_f1(a: np.ndarray, b: np.ndarray, tol: int = 2) -> float:
    """边缘 F1：衡量「细节保留」而不是「像素接近」。

    SSIM/PSNR 会奖励「简化」——把画面压成大色块，像素差反而更小（实测两个
    版本在 700/1200/2000 三种尺寸下，低分辨率版 SSIM 都略高，但人眼看它更糊）。
    原因是它们衡量的是逐像素接近度，不关心「那里原来有一条线，现在没了」。

    边缘 F1 正是补这个：先把两张图的边缘都提取出来，再看原图的边缘有多少被
    保住了（召回）、SVG 的边缘有多少是真的（精确）。
    容差 tol 允许 1~2px 的位置偏移（矢量化本来就会有亚像素位移）。

    返回 0..1，越高说明细节保留越好。
    """
    try:
        import cv2
    except Exception:
        return float("nan")
    ga = cv2.cvtColor(a.astype(np.uint8), cv2.COLOR_RGB2GRAY)
    gb = cv2.cvtColor(b.astype(np.uint8), cv2.COLOR_RGB2GRAY)
    # Canny 的自适应阈值：按中位数定，跨图可比
    def edges(g):
        lo = max(10, int(np.median(g) * 0.4))
        hi = max(30, int(np.median(g) * 1.2))
        return cv2.Canny(g, lo, hi) > 0
    ea, eb = edges(ga), edges(gb)
    if not ea.any() and not eb.any():
        return 1.0
    if not ea.any() or not eb.any():
        return 0.0
    k = np.ones((2 * tol + 1, 2 * tol + 1), np.uint8)
    da = cv2.dilate(ea.astype(np.uint8), k) > 0      # 原图边缘的容差邻域
    db = cv2.dilate(eb.astype(np.uint8), k) > 0      # SVG 边缘的容差邻域
    recall = float((eb & da).sum()) / max(1, int(ea.sum()))     # 原图边缘被覆盖的比例
    precision = float((ea & db).sum()) / max(1, int(eb.sum()))  # SVG 边缘是对的比例
    if recall + precision <= 0:
        return 0.0
    return float(2 * recall * precision / (recall + precision))


# ---------------------------------------------------------------- 主入口


def compare(src: str, svg: str | os.PathLike, max_side: int = 1600) -> dict:
    """原图 vs SVG 渲染结果。

    参数
    ----
    src       : 原图路径
    svg       : SVG 文本或路径
    max_side  : 工作尺寸上限（大图按比例缩小后再比，省渲染时间）

    返回 {ssim, psnr, de, width, height, ok}
    """
    from PIL import Image
    ref_im = Image.open(src).convert("RGB")
    w, h = ref_im.size
    if max(w, h) > max_side:
        sc = max_side / float(max(w, h))
        w, h = max(1, int(round(w * sc))), max(1, int(round(h * sc)))
        ref_im = ref_im.resize((w, h), Image.LANCZOS)
    ref = np.asarray(ref_im)

    shot = render_svg(svg, w, h)
    if shot is None:
        return {"ok": False, "ssim": 0.0, "psnr": 0.0, "de": float("nan"),
                "width": w, "height": h}
    return {
        "ok": True,
        "ssim": round(ssim(ref, shot), 4),
        "psnr": round(psnr(ref, shot), 2),
        "de": round(delta_e(ref, shot), 2),
        "edge_f1": round(edge_f1(ref, shot), 4),
        "width": w,
        "height": h,
    }


def format_row(name: str, m: dict) -> str:
    """一行可读结果，便于批量对比。"""
    if not m.get("ok"):
        return "%-28s 渲染失败" % name
    return "%-22s SSIM %.4f  PSNR %6.2f dB  dE %6.2f  EdgeF1 %.4f" % (
        name, m["ssim"], m["psnr"], m["de"], m.get("edge_f1", float("nan")))
