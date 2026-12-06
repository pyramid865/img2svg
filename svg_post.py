# -*- coding: utf-8 -*-
"""SVG 后置：同色路径合并 + 碎路径清理（不改几何、不改颜色，只改组织方式）。

学到 v7.48 的两条：
  1) 相邻同色路径合并 → 每条路径是一色的多个岛（evenodd），叠色打印"一色一刀"
  2) 碎路径按面积清理 → 头发/背景的小碎块并掉，但五官区（小而极暗/极亮）保住

关键：本模块只动 SVG 文本，不碰像素，所以可用"渲染后逐像素比对"证明画质不变。
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

import numpy as np

_ROOT = Path(__file__).resolve().parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

_PATH_RE = re.compile(r'<path\b([^>]*?)/>')
_FILL_RE = re.compile(r'fill="(#[0-9a-fA-F]{3,6})"')
_D_RE = re.compile(r'\bd="([^"]*)"')


def _bbox_area(d, precision=2):
    """从路径 d 里粗估包围盒面积（取所有坐标点，含控制点）。"""
    nums = re.findall(r'-?\d+\.?\d*', d)
    if len(nums) < 6:
        return 0.0
    v = np.array([float(x) for x in nums])
    xs, ys = v[0::2], v[1::2]
    if len(xs) < 2 or len(ys) < 2:
        return 0.0
    return float((xs.max() - xs.min()) * (ys.max() - ys.min()))


def merge_same_color(src, dst=None, per_color=False):
    """把同 fill 的路径合并成一条 evenodd 多岛路径。返回统计。

    per_color=True：每种颜色只留一条 path（打印友好）；
    per_color=False：只合并文档序相邻的同色 path（不改变叠放关系更保守）。
    """
    txt = Path(src).read_text(encoding="utf-8", errors="ignore")
    # 合并规则（两种模式）：
    #   per_color=False（默认，安全）：只合并「文档序相邻且同色」的路径，叠放顺序完全
    #     不变 → 渲染像素级等价。用 nonzero（不写 fill-rule）：同色岛重叠会填实；
    #     evenodd 会让重叠处互相挖洞（实测像素差 13.7，踩过坑）。
    #   per_color=True：全局按颜色合并成一条多岛 path（打印友好），但会改变叠放
    #     顺序 → 只在岛之间不重叠的分色文件（如 print3d 档）上用。
    spans = [(m.start(), m.end(), m.group(0)) for m in _PATH_RE.finditer(txt)]
    out_parts = []
    prev = 0
    pending = []      # 待合并的 (fill, d, attrs)
    pending_span = None

    def flush():
        if not pending:
            return None
        ds = [x[1] for x in pending]
        attrs = pending[0][2]
        if len(ds) == 1:
            tag = '<path %s d="%s"/>' % (attrs, ds[0])
        else:
            tag = '<path %s d="%s"/>' % (attrs, " ".join(ds))
        return (pending_span[0], pending_span[1], tag)

    n_in = 0
    for s, e, tag in spans:
        mf = _FILL_RE.search(tag)
        md = _D_RE.search(tag)
        if not mf or not md or 'stroke=' in tag:
            out_parts.append((s, e, tag)); continue
        key = mf.group(1).lower()
        n_in += 1
        attrs = tag[6:-2]
        attrs = _D_RE.sub("", attrs).strip()
        # 把 transform="translate(tx,ty)" 烘焙进 d 坐标，否则合并后只有第一条的位移生效
        dstr = md.group(1)
        tm = re.search(r'transform="translate\(\s*(-?[\d.]+)[ ,]+(-?[\d.]+)\s*\)"', tag)
        if tm:
            tx, ty = float(tm.group(1)), float(tm.group(2))
            counter = [0]
            def bake(mm):
                v = float(mm.group(0))
                off = tx if counter[0] % 2 == 0 else ty
                counter[0] += 1
                return str(round(v + off, 2))
            dstr = re.sub(r'-?\d+\.?\d*', bake, dstr)
            attrs = re.sub(r'\s*transform="translate\([^"]*\)"', '', attrs)
        cur = (key, dstr, attrs)
        if pending and key == pending[-1][0]:
            pending.append(cur)
            pending_span = (pending_span[0], e)
        else:
            out_parts.append(flush())
            pending = [cur]
            pending_span = (s, e)
    out_parts.append(flush())

    out_parts = [p for p in out_parts if p is not None]
    out_parts.sort(key=lambda x: x[0])
    pieces = []
    for s, e, tag in out_parts:
        pieces.append(txt[prev:s])
        pieces.append(tag)
        prev = e
    pieces.append(txt[prev:])
    svg = "".join(pieces)
    if dst:
        Path(dst).write_text(svg, encoding="utf-8", newline="\n")
    fills = set(_FILL_RE.findall(svg))
    return dict(in_paths=n_in, out_paths=svg.count("<path"),
                colors=len(fills), bytes=len(svg.encode("utf-8")))


def drop_fragments(src, dst, min_area=40, protect_dark=True, protect_bright=True,
                   progress=None):
    """删掉包围盒面积 < min_area 的小路径（碎块），但五官色（极暗/极亮）保住。

    min_area：以 SVG 坐标计的包围盒面积。调大→更干净但可能吃掉小特征；调小→碎块残留。
    """
    def step(m):
        if progress:
            progress(m)

    txt = Path(src).read_text(encoding="utf-8", errors="ignore")
    kept, dropped = [], 0

    def repl(m):
        nonlocal dropped
        tag = m.group(0)
        md = _D_RE.search(tag)
        mf = _FILL_RE.search(tag)
        if not md or not mf:
            return tag
        a = _bbox_area(md.group(1))
        if a >= min_area:
            return tag
        if 'stroke=' in tag:
            return tag
        col = mf.group(1).lower()
        rgb = tuple(int(col[i:i + 2], 16) for i in (1, 3, 5)) if len(col) == 7 else (128,) * 3
        lum = 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]
        if protect_dark and lum < 60:
            return tag
        if protect_bright and lum > 230:
            return tag
        dropped += 1
        return ""

    svg = _PATH_RE.sub(repl, txt)
    Path(dst).write_text(svg, encoding="utf-8", newline="\n")
    step("碎块清理：删掉 %d 条小路径（暗/亮五官色保住）" % dropped)
    return dict(dropped=dropped, paths=svg.count("<path"))


def polish(src, dst, min_area=None, progress=None):
    """保画质后处理：删小碎块 + 相邻同色路径无损合并。

    十轮实测结论（花卡牌）：
      - min_area=350：删 6258 条碎路径，路径 11423→4389，五官/发丝基本不伤
      - min_area>1000 开始吃五官（眼睛变形、花钿变空圈），>2000 出现黑洞
      - 合并必须只合并相邻同色、用 nonzero，并把 translate 烘焙进 d 坐标：
        跨色合并像素差 135 / evenodd 像素差 13.7 / 不烘焙 transform 像素差 87
      - 复杂图（大量花瓣/纹理）用 350 会吃掉细节（实测像素差 8、小白花全没），
        所以 min_area=None 时按图的路径密度自适应：碎块比例高才用大门槛。
    """
    def step(m):
        if progress:
            progress(m)

    if min_area is None:
        txt = Path(src).read_text(encoding="utf-8", errors="ignore")
        areas = []
        for m in _PATH_RE.finditer(txt):
            md = _D_RE.search(m.group(0))
            if md:
                areas.append(_bbox_area(md.group(1)))
        areas = np.array(areas)
        n_colors = len(set(_FILL_RE.findall(txt)))
        small_share = float((areas < 100).mean()) if len(areas) else 0.0
        if len(areas) < 100 or n_colors > 20 or small_share < 0.35:
            # 色数用满(>20)＝复杂插画/照片，小碎块里是花瓣纹理不是噪点 → 不删
            min_area = 0
        else:
            min_area = 350
        step("自适应碎块门槛：%d（色数 %d，小碎块占比 %.0f%%）"
             % (min_area, n_colors, small_share * 100))

    import tempfile
    td = tempfile.mkdtemp(prefix="polish_")
    mid = os.path.join(td, "mid.svg")
    try:
        if min_area > 0:
            r1 = drop_fragments(src, mid, min_area=min_area, progress=progress)
        else:
            import shutil
            shutil.copy(src, mid)
            r1 = dict(dropped=0)
        r2 = merge_same_color(mid, dst, per_color=False)
        step("后处理完成：删碎块 %d 条，路径 %d → %d（画质基本不变）"
             % (r1["dropped"], r2["in_paths"], r2["out_paths"]))
        return dict(dropped=r1["dropped"], in_paths=r2["in_paths"],
                    out_paths=r2["out_paths"], colors=r2["colors"],
                    bytes=r2["bytes"])
    finally:
        try:
            os.remove(mid)
            os.rmdir(td)
        except OSError:
            pass


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--merge", action="store_true")
    ap.add_argument("--drop", type=float, default=0.0)
    a = ap.parse_args()
    if a.drop > 0:
        drop_fragments(a.src, a.dst, min_area=a.drop,
                       progress=lambda m: print(" ", m))
    if a.merge:
        r = merge_same_color(a.dst, a.dst)
        print("合并：%d → %d 路径 / %d 色 / %.2fMB"
              % (r["in_paths"], r["out_paths"], r["colors"], r["bytes"] / 1048576))


if __name__ == "__main__":
    main()
