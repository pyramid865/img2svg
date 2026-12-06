"""转换结果的画质数据，给界面底部状态条用。

全部是自研实现：标准 SSIM / PSNR / MAE 公式 + 文件与 SVG 结构统计。
只做展示，不参与任何转换决策——画质目标仍以放大看图为准。
"""
from __future__ import annotations

import io
import os
import re
import time

import numpy as np
from PIL import Image


def _shrink_svg_root(svg: str, max_dim: int) -> str:
    """把 SVG 根节点的 width/height 改小，让渲染器直接出小图（避免大图栅格化卡界面）。

    viewBox 保持不变，所以画面内容不变，只是渲染分辨率降低。
    """
    end = svg.find(">")
    if end < 0:
        return svg
    head = svg[: end + 1]
    head2 = re.sub(r'(\bwidth=")[^"]+(")', r"\g<1>%d\g<2>" % max_dim, head, count=1)
    head2 = re.sub(r'(\bheight=")[^"]+(")', r"\g<1>%d\g<2>" % max_dim, head2, count=1)
    return head2 + svg[end + 1 :]


def _render_small(dst: str, max_dim: int) -> Image.Image:
    """把成品 SVG 渲染成白底小图。渲染器缺失时返回 None，由调用方降级。"""
    import resvg_py  # 延迟导入：没有渲染器时不影响主流程

    with open(dst, "r", encoding="utf-8", errors="replace") as f:
        svg = f.read()
    png = resvg_py.svg_to_bytes(_shrink_svg_root(svg, max_dim))
    im = Image.open(io.BytesIO(png)).convert("RGBA")
    bg = Image.new("RGB", im.size, "white")
    bg.paste(im, mask=im.split()[3])
    return bg


def _ssim(a: np.ndarray, b: np.ndarray, win: int = 7) -> float:
    """结构相似度：0~1 越大越像原图。用 7×7 局部窗口的标准公式。"""
    import cv2

    a = a.astype(np.float32)
    b = b.astype(np.float32)
    k = (win, win)
    ma = cv2.blur(a, k)
    mb = cv2.blur(b, k)
    ma2, mb2 = ma * ma, mb * mb
    va = cv2.blur(a * a, k) - ma2
    vb = cv2.blur(b * b, k) - mb2
    vab = cv2.blur(a * b, k) - ma * mb
    c1 = (0.01 * 255.0) ** 2
    c2 = (0.03 * 255.0) ** 2
    m = ((2 * ma * mb + c1) * (2 * vab + c2)) / (
        (ma2 + mb2 + c1) * (va + vb + c2)
    )
    return float(np.clip(np.mean(m), 0.0, 1.0))


def measure(src: str, dst: str, max_dim: int = 512) -> dict:
    """统计一张转换结果的数据。任何异常都降级返回，绝不影响转换本身。"""
    t0 = time.time()
    out = {
        "orig": "", "orig_mb": 0.0, "svg_mb": 0.0,
        "paths": 0, "gradients": 0, "colors": 0,
        "ssim": None, "psnr": None, "mae": None,
    }
    try:
        with Image.open(src) as im0:
            ow, oh = im0.size
        out["orig"] = "%d×%d" % (ow, oh)
        out["orig_mb"] = os.path.getsize(src) / 1e6
        out["svg_mb"] = os.path.getsize(dst) / 1e6
        with open(dst, "r", encoding="utf-8", errors="replace") as f:
            svg = f.read()
        out["paths"] = svg.count("<path")
        out["gradients"] = svg.count("<linearGradient") + svg.count("<radialGradient")
        out["colors"] = len(set(re.findall(r'fill="(#[0-9A-Fa-f]{6})"', svg)))
    except Exception:
        pass

    try:
        rend = _render_small(dst, max_dim)
        with Image.open(src) as im0:
            orig = im0.convert("RGB")
        # 原图也缩到同尺寸再比，避免 3600×3600 逐像素计算拖慢界面
        orig = orig.resize(rend.size, Image.Resampling.LANCZOS)
        a = np.asarray(orig, dtype=np.float32)
        b = np.asarray(rend, dtype=np.float32)
        mse = float(np.mean((a - b) ** 2))
        out["ssim"] = _ssim(a, b)
        out["psnr"] = 99.0 if mse <= 1e-9 else 10.0 * np.log10((255.0 ** 2) / mse)
        out["mae"] = float(np.mean(np.abs(a - b)))
    except Exception:
        pass

    out["calc_seconds"] = time.time() - t0
    return out


def format_line(m: dict, took: float | None = None) -> str:
    """拼成一行中文状态条，字段含义一目了然。"""

    def _ssim_txt(v):
        return "%.2f%%" % (v * 100) if isinstance(v, (int, float)) else "—"

    def _db_txt(v):
        return "%.2f dB" % v if isinstance(v, (int, float)) else "—"

    sec = took if took is not None else m.get("calc_seconds", 0)
    return (
        "原图 %s (%.2f MB)   |   SVG %.2f MB   |   矢量图元 %s · 色 %s   |   "
        "达原度 SSIM %s   |   PSNR %s   |   耗时 %.2f s"
        % (
            m.get("orig") or "—",
            m.get("orig_mb", 0.0),
            m.get("svg_mb", 0.0),
            "{:,}".format(m.get("paths", 0)),
            "{:,}".format(m.get("colors", 0)),
            _ssim_txt(m.get("ssim")),
            _db_txt(m.get("psnr")),
            sec,
        )
    )
