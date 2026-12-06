# -*- coding: utf-8 -*-
"""v9.0.0 画质优先引擎：放弃「先合并色块」，改为直接对原图高保真描摹。

为什么有这个引擎（用户 2026-11-30 明确指出）：
  v7/v8 那条「先把图合并成大色块、再描边」的路线，在合并那一步就把
  眼睛高光/睫毛/发丝/嘴角这些「让人看出是张脸」的关键细节揉没了，
  所以再怎么加圆弧、调参数、选档都是废墟上装修，画质糊成一团。
  实测把描摹工具直接对着原图描，五官、发丝、衣物花纹全部保住，
  整图几乎和原图一样 —— 这才是追平嘻嘻宝的正确地基。

已知代价（必须诚实记录，不掩盖）：
  直接描摹的色数远高于嘻嘻宝（档6 约 4900 色 vs 嘻嘻宝 143 色），
  对 3D 打印叠色不现实。用户明确选择「先保画质，色数以后再说」。
  压低色数又不伤五官，是下一个要攻的硬骨头（嘻嘻宝的核心技术）。

流程：
  1) vtracer 直接对原图高保真描摹（spline 模式，纯色块分层，无位图底图）
  2) 归一化 viewBox + 标注 data-engine="v9"
  3) 统计色数/路径数 + XML 自检 + 写盘

对外入口：
  trace(src, dst, progress=None, color_precision=6) -> dict
  CLI：python v9_engine.py 输入图 输出.svg [--color-precision 6]

设计原则（用户长期约定）：
  - 唯一目标＝画质四条：色块清晰 / 边界清晰 / 边缘不毛糙 / 无异常黑白点。
  - 输出仍是分层纯色块 SVG，给 3D 打印叠色；不塞位图底图。
  - 主程序 linefirst / core / v8_engine 一个字不改，本模块是并行的新引擎。
"""
import io
import os
import re
import sys
import time
from pathlib import Path

_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(_ROOT))

import vtracer

# --------------------------------------------------------------------------- #
# 描摹参数（脸部特写实测标定，2026-11-30）
# --------------------------------------------------------------------------- #
# color_precision：用多少档颜色去描。调大→色更多、背景光效更细腻；调小→色少但
#   大块平涂更明显。v9.2 起定 8（满档）：6 档时眼睛的紫→深紫→黑会并成一层，
#   放大看就是"一团紫"，没有眼白和瞳孔。
DEFAULT_COLOR_PRECISION = 8
FILTER_SPECKLE = 4        # 多小的碎点直接丢。调大→画面干净但丢细发丝；调小→细节多但可能脏
LAYER_DIFFERENCE = 4      # 相邻层色差阈值。调大→分层少更整；调小→层次多但可能碎。
                          # v9.2 从 12 降到 4：12 会把虹膜/瞳孔/高光的层次并掉。
CORNER_THRESHOLD = 30     # 多大转角算拐角。调大→更圆顺；调小→更贴原形状
LENGTH_THRESHOLD = 2.0    # 多短的曲线段丢弃。调大→干净；调小→更贴细节
SPLICE_THRESHOLD = 30     # 相邻曲线拼接阈值。调大→路径少；调小→更贴原图
PATH_PRECISION = 2        # 坐标小数位。调大→体积大但更精确；调小→体积小

# 描摹前的「保边平滑」（v9.2 新增）
# 为什么需要：背景是平滑渐变，直接描会被切成上千个灰度接近的小色块，堆在一起就是
#   一片灰噪声，整图看着"脏"。先用双边滤波把渐变压成平台，渐变的碎块就没了；
#   双边滤波是"保边"的，人物轮廓不会被推开。
# d：每个像素参考多远。调大→更平滑也更慢；调小→省时间但压不平。定 9。
# sigma_color：多大的色差算"同一个颜色"。这是最关键的一个：
#   调大→背景越干净，但腮红会被当成同一个肤色抹掉；调小→腮红保住但灰点回来。定 45。
# sigma_space：空间范围，和 d 配套。定 9。
PRE_SMOOTH_D = 9
PRE_SMOOTH_SIGMA_COLOR = 45.0
PRE_SMOOTH_SIGMA_SPACE = 9.0


def pre_smooth(src, dst_png):
    """双边保边平滑，返回临时 png 路径。失败时返回原图路径。"""
    try:
        import cv2
        import numpy as np
        bgr = cv2.imdecode(np.fromfile(str(src), np.uint8), cv2.IMREAD_COLOR)
        if bgr is None:
            return str(src)
        sm = cv2.bilateralFilter(bgr, PRE_SMOOTH_D, PRE_SMOOTH_SIGMA_COLOR,
                                 PRE_SMOOTH_SIGMA_SPACE)
        cv2.imencode(".png", sm)[1].tofile(str(dst_png))
        return str(dst_png)
    except Exception:
        return str(src)


def trace(src, dst, progress=None, color_precision=DEFAULT_COLOR_PRECISION,
          colors=None, chroma_boost=0.2, presmooth=True, smooth=False):
    """直接对原图描摹，输出分层纯色块 SVG。返回统计 dict。

    colors：可选，把结果的颜色合并到这么多色（打印叠色用）。None=保持全色（画质最好）。
      实现方式是「先全色描好，再只在 SVG 层合并相近颜色」，几何不动，所以不会发白发糊。
    chroma_boost：降色时比色的明度权重，默认 0.2（更重视色相，防止淡粉肤色被归成白色）。
    smooth：v8.4 起默认关。原 geom_smooth 会把 vtracer 的贝塞尔曲线拆成直线折线，
      还给每个色块加一圈同色描边，相邻描边叠起来＝下巴/脸颊出现多道粗线（用户实测
      2026-12-03 指出"线条这么粗、下巴好几个线"）。实测关掉后是干净细单线、近白缝
      占比仍为 0（降色本身已把缝填上），所以不再做这道破坏性平滑。需要时可手动开。
    """
    t0 = time.time()

    def step(msg):
        if progress:
            progress(msg)

    step("直接高保真描摹原图（不做合并分色，五官细节全保留）…")
    in_path = str(src)
    tmp_png = None
    if presmooth:
        tmp_png = str(Path(dst).with_suffix("")) + ".presmooth.png"
        in_path = pre_smooth(src, tmp_png)
        step("已做保边平滑（压掉背景渐变噪点）")
    vtracer.convert_image_to_svg_py(
        in_path, str(dst),
        colormode="color", mode="spline",
        filter_speckle=FILTER_SPECKLE,
        color_precision=color_precision,
        layer_difference=LAYER_DIFFERENCE,
        corner_threshold=CORNER_THRESHOLD,
        length_threshold=LENGTH_THRESHOLD,
        splice_threshold=SPLICE_THRESHOLD,
        path_precision=PATH_PRECISION)
    if tmp_png:
        try:
            os.remove(tmp_png)
        except OSError:
            pass

    svg = Path(dst).read_text(encoding="utf-8", errors="ignore")

    # 可选：SVG 层降色（几何不动，只合并相近 fill，绝不发白）
    n_after = None
    if colors:
        step("SVG 层合并相近颜色到 %d 色…" % colors)
        try:
            import svg_reduce
            r = svg_reduce.reduce_svg(str(dst), str(dst), colors, chroma_boost)
            n_after = r["new_colors"]
            svg = Path(dst).read_text(encoding="utf-8", errors="ignore")
            step("降色完成：%d → %d 色" % (r["orig_colors"], r["new_colors"]))
        except Exception as exc:
            step("降色跳过（%s），保留全色" % type(exc).__name__)

    # 标注引擎来源（vtracer 原始输出头部是 <!-- Generator: ... -->）
    if "<svg " in svg and 'data-engine=' not in svg[:400]:
        svg = svg.replace("<svg ", '<svg data-engine="v9" ', 1)
    Path(dst).write_text(svg, encoding="utf-8", newline="\n")

    # 可选：边界平滑（只动形状，不动颜色）。v9.2 起默认开。
    # 台阶是像素级问题：放大看锯齿毛糙。做法是保拐角拉普拉斯平滑 + 同色微描边封缝。
    if smooth:
        step("边界平滑（去掉像素台阶）…")
        try:
            import geom_smooth
            geom_smooth.smooth_svg(str(dst), str(dst), iters=2, lam=0.5, seal=0.8)
            svg = Path(dst).read_text(encoding="utf-8", errors="ignore")
        except Exception as exc:
            step("平滑跳过（%s）" % type(exc).__name__)

    # XML 自检后回写
    try:
        import xml.etree.ElementTree as _ET
        _ET.fromstring(svg)
    except Exception as exc:
        raise RuntimeError("v9 引擎输出 XML 非法，拒绝写盘：%s" % exc)
    Path(dst).write_text(svg, encoding="utf-8", newline="\n")

    fills = set(re.findall(r'fill="(#[0-9a-fA-F]{3,6})"', svg))
    step("完成：色数 %d，路径 %d" % (len(fills), svg.count("<path")))

    return dict(mode="v9", src=str(src), dst=str(dst),
                color_precision=color_precision,
                target_colors=colors,
                colors=len(fills), paths=svg.count("<path"),
                arcs=len(re.findall(r"\bA ", svg)),
                bytes=os.path.getsize(dst), seconds=round(time.time() - t0, 1))


def main():
    import argparse
    ap = argparse.ArgumentParser(description="v9 画质优先引擎：直接对原图高保真描摹")
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--color-precision", type=int, default=DEFAULT_COLOR_PRECISION,
                    help="描摹颜色档位，默认 8；调大色更多更细、调小色少但更平涂")
    ap.add_argument("--colors", type=int, default=None,
                    help="可选：把结果降色到这么多色（打印用）；不给=保持全色画质最好")
    ap.add_argument("--chroma-boost", type=float, default=0.2,
                    help="降色时的明度权重，默认0.2；调小更保肤色色相")
    ap.add_argument("--no-presmooth", action="store_true", help="关掉描摹前的保边平滑")
    ap.add_argument("--smooth", action="store_true",
                    help="开启描摹后的边界平滑（v8.4 起默认关：它会拆曲线+加描边，"
                         "实测让线条变粗、下巴出现多道线；仅特殊需要时开）")
    a = ap.parse_args()
    r = trace(a.src, a.dst, color_precision=a.color_precision,
              colors=a.colors, chroma_boost=a.chroma_boost,
              presmooth=not a.no_presmooth, smooth=a.smooth)
    print("%s → %s" % (a.src, a.dst))
    print("色阶档=%d 色数=%d 路径=%d 圆弧=%d 大小=%.2fMB 耗时=%.1fs"
          % (r["color_precision"], r["colors"], r["paths"], r["arcs"],
             r["bytes"] / 1048576.0, r["seconds"]))


if __name__ == "__main__":
    main()
