# -*- coding: utf-8 -*-
"""打印体检（3D 叠色打印前检查）——自研模块。

借鉴思路来源：Lumina-Vec 的 printcheck（打印前告诉你这张图好不好打）。
但实现完全自研、且更贴合本工具：
  * 对方：先把 SVG 用无头浏览器渲染成图，再数像素 —— 慢，且依赖 node/playwright。
  * 本模块：直接从量化后的色块图统计 —— 无渲染、无外部依赖、毫秒级。

回答四个打印最关心的问题（全部用大白话，见 report_text()）：
  1. 要几卷料？        —— 颜色种类数
  2. 有多少个色块？    —— 连通域数量
  3. 有多少小碎块打不出来？—— 面积小于一个"挤出点"的色块数
  4. 细线区域占多少？  —— 比一根喷嘴线还细的色块面积占比

"一个挤出点多大"需要知道打印尺寸。本工具全自动、不让人填参数，
所以按行业常见默认估算：长边 PRINT_LONG_MM=200mm，喷嘴 LINE_MM=0.42mm。
这两个默认值只影响"碎块/细线"的估算口径，不影响颜色数、色块数这类硬指标。
要按自己的尺寸算，改这两个常量即可（说明书里有大白话解释）。
"""

from __future__ import annotations

import numpy as np

try:
    import cv2
except Exception:  # pragma: no cover
    cv2 = None

# 打印尺寸估算口径（大白话见 参数说明书-通俗版.md）
PRINT_LONG_MM = 200.0   # 假设成品长边多少厘米( mm )——200=20cm，常见摆件尺寸
LINE_MM = 0.42          # 喷嘴挤出一条线的宽度(mm)——0.42 是 0.4mm 喷嘴的常见值


def bead_px(work_w: int, print_long_mm: float = PRINT_LONG_MM,
            line_mm: float = LINE_MM) -> float:
    """一条挤出线在色块图上占多少像素。工作图越宽/打印越小，这个值越大。"""
    if work_w <= 0 or print_long_mm <= 0:
        return 0.0
    return max(0.0, float(line_mm) * float(work_w) / float(print_long_mm))


def check(fill: np.ndarray, print_long_mm: float = PRINT_LONG_MM,
          line_mm: float = LINE_MM) -> dict:
    """从色块填色图统计可打印性。fill: HxWx3 uint8（每个像素已是实色）。

    返回 dict：colors / regions / tiny_regions / thin_area_pct /
    bead_px / print_mm / line_mm / verdict / level。
    任何异常都返回安全值，绝不让体检把转换拖垮。
    """
    empty = dict(colors=0, regions=0, tiny_regions=0, thin_area_pct=0.0,
                 bead_px=0.0, print_mm=print_long_mm, line_mm=line_mm,
                 verdict="体检未完成", level="none")
    if fill is None or not hasattr(fill, "shape") or fill.ndim != 3:
        return empty
    h, w = fill.shape[:2]
    if h == 0 or w == 0:
        return empty

    bp = bead_px(w, print_long_mm, line_mm)
    # 颜色种类：按 RGB 三通道打包成 int，避免逐像素 tuple 慢
    key = ((fill[..., 0].astype(np.int64) << 16)
           | (fill[..., 1].astype(np.int64) << 8)
           | fill[..., 2].astype(np.int64))
    colors = int(np.unique(key).size)

    if cv2 is None:
        empty.update(colors=colors, bead_px=round(bp, 2))
        return empty

    # 量化图的色块边界有大量 1px 锯齿噪点，直接数连通域会得到几十万"块"，
    # 那不是真正的独立色块。先用小半径开运算把这些边界毛刺抹平，再数块，
    # 得到的才是"切片软件眼里真正分开的颜色岛"。
    dot_area = max(1.0, bp * bp)          # 一个"挤出点"大约占多少像素面积
    k = max(3, int(round(bp)))
    k = k if k % 2 == 1 else k + 1
    ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))

    tiny = 0
    regions = 0
    thin_px = 0
    total = h * w
    for c in np.unique(key):
        mask = (key == c).astype(np.uint8)
        # 抹掉边界毛刺后的"干净色块"
        clean = cv2.morphologyEx(mask, cv2.MORPH_OPEN, ker)
        n, lab = cv2.connectedComponents(clean, connectivity=4)
        regions += max(0, n - 1)          # 去掉 label 0（背景）
        if n > 1:
            sizes = np.bincount(lab.ravel())[1:]
            tiny += int((sizes < dot_area).sum())
        # 细线区：被开运算抹掉的部分 = 比喷嘴还细的地方
        thin_px += int(np.count_nonzero(mask & (clean == 0)))

    thin_pct = round(100.0 * thin_px / max(1, total), 2)
    tiny_ratio = round(100.0 * tiny / max(1, regions), 1)

    # 一句话结论 + 等级（给 GUI 徽标和报告用）。
    # 用「比例」而非绝对数：真实插画碎块数天然有上千，绝对数阈值没有区分度。
    # 细线占比 < 8% 且碎块占比 < 30% 才算好打；这是我方 5 张真实图实测分布
    # （碎块占比 39~60%、细线 7~27%）之外的更优区间，用于识别真正简单的图。
    if thin_pct < 8 and tiny_ratio < 30:
        level, verdict = "good", "碎块和细线都少，很好打"
    elif thin_pct < 18 and tiny_ratio < 55:
        level, verdict = "ok", "细节较多，可以打，留意细处"
    else:
        level, verdict = "warn", "细节很多，细处可能打不出来，建议先看预览"

    return dict(colors=colors, regions=int(regions), tiny_regions=int(tiny),
                tiny_ratio=tiny_ratio, thin_area_pct=thin_pct, bead_px=round(bp, 2),
                print_mm=print_long_mm, line_mm=line_mm,
                verdict=verdict, level=level)


def report_text(r: dict) -> str:
    """把体检结果写成给非技术用户看的一段中文报告。"""
    if not r or r.get("level") == "none":
        return "打印体检：未能完成（不影响转换出的文件）"
    band_line = ""
    # v7.26.0：实心轮廓带是额外一种深色料，打印前必须提醒用户备料。
    if r.get("band_px"):
        thr_note = ""
        if r.get("band_heat_min"):
            thr_note = "，轮廓门槛 %.2f%s" % (
                r.get("band_heat_min", 0.0),
                "（按本图自动定）" if r.get("band_auto") else "")
        band_line = ("· 另加 %dpx 实心轮廓带：%d 条，覆盖画面 %.1f%%%s "
                     "—— 找回发丝/五官用的深色色片，要多备一卷深色料\n"
                     % (r.get("band_px", 0), r.get("band_paths", 0),
                        r.get("band_coverage", 0.0), thr_note))
    # v7.27.0：断口已接上，报告里说一句，方便确认轮廓连续。
    if r.get("bridged"):
        band_line += ("· 接上断线 %d 处 —— 头发/轮廓不会断成两截\n"
                      % r.get("bridged", 0))
    return ("打印体检（按长边 %.0fcm、喷嘴 %.2fmm 估算）\n"
            "· 颜色 %d 种 —— 需要准备这么多卷料（或换这么多次料）\n"
            "· 色块 %d 块\n"
            "· 打不出的小碎块 %d 处（占 %.0f%%）—— 比一个挤出点还小，可能被跳过或挤成小疙瘩\n"
            "· 细线区域 %.1f%% —— 比一根喷嘴线还细的地方占整幅的比例\n"
            "%s"
            "结论：%s\n\n"
            "说明：颜色种类多 = 换料次数多、更费时间；想省事可以把颜色数调少再转一次。"
            % (r.get("print_mm", 0) / 10.0, r.get("line_mm", 0),
               r.get("colors", 0), r.get("regions", 0),
               r.get("tiny_regions", 0), r.get("tiny_ratio", 0.0),
               r.get("thin_area_pct", 0.0), band_line, r.get("verdict", "")))


def short_badge(r: dict) -> str:
    """给已完成卡片用的极简一行：颜色数 + 体检等级。"""
    if not r or r.get("level") == "none":
        return ""
    mark = {"good": "✓", "ok": "·", "warn": "!"}.get(r.get("level"), "")
    short = {"good": "很好打", "ok": "可以打", "warn": "细节多"}
    return "%s打印体检：%d 色 · %s" % (mark, r.get("colors", 0),
                                      short.get(r.get("level"), "已体检"))
