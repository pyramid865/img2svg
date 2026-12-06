#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v8.0.0 对标评测台：把「我们」和「嘻嘻宝」的 SVG 拆开数，给出可比的画质结构数字。

用法：
  python v8_bench.py 我们.svg 嘻嘻宝.svg [--label 名字] [--json 结果.json] [--html 对照.html]

输出指标（大白话）：
  笔画总数      = SVG 里有多少条 path（一条笔画）
  独立色块      = 自己有颜色、没有描边的闭合块；这个数越接近嘻嘻宝，细节越不被并成大块
  补缝描边      = 和色块同色、只有 0.3 像素宽的描边；它不画细节，只防露白缝
  彩色细线      = 真的在用颜色画头发/睫毛/高光的细笔画
  颜色数        = 用了多少种不同的填充色
  极小碎点      = 非常小的笔画数量；太多就是噪点/黑白点
  曲线/直线/圆弧 = 笔画的画法分布；圆弧多＝边缘顺滑，直线多＝容易毛糙

参数说明：
  SEAM_W_MAX（0.5）：描边宽度不超过这个值就算「补缝」而不是「画线」。
      调大→更多细线被当成补缝（数字变小）；调小→补缝可能被算成细线。定 0.5 是因为我们补缝写死 0.3。
  TINY_AREA（9）：估算面积小于 9 平方像素的笔画算极小碎点。
      调大→更多小块被记为碎点；调小→只抓最极端的。定 9 是 3×3 像素，正好是肉眼能看见的下限。
  注意：面积是从路径坐标粗略估算的（圆弧命令的 control 参数会带进误差），
        只看相对趋势，不做绝对精度断言。
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree as ET

SEAM_W_MAX = 0.5
TINY_AREA = 9.0
NUM_RE = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?")
NS_RE = re.compile(r"\{[^}]*\}")
EMPTY = {"", "none", "transparent", "url(none)"}


def _tag(elem) -> str:
    return NS_RE.sub("", elem.tag or "")


def _num(s, default=None):
    try:
        return float(s)
    except (TypeError, ValueError):
        return default


def _effective(elem, inherited: dict) -> dict:
    cur = dict(inherited)
    for key in ("fill", "stroke", "stroke-width", "opacity", "display"):
        val = elem.get(key)
        if val is not None:
            cur[key] = val.strip()
    return cur


def _bbox_area(d: str) -> float:
    """粗略估算路径包围盒面积，只用于找极小碎点的相对趋势。"""
    nums = [_num(x) for x in NUM_RE.findall(d)]
    nums = [x for x in nums if x is not None]
    if len(nums) < 4:
        return 0.0
    xs, ys = nums[0::2], nums[1::2]
    return max(0.0, (max(xs) - min(xs)) * (max(ys) - min(ys)))


def analyse(svg: Path) -> dict:
    tree = ET.parse(str(svg))
    root = tree.getroot()
    viewbox = root.get("viewBox", "")
    out = {
        "file": svg.name,
        "size_mb": round(svg.stat().st_size / 1024 / 1024, 2),
        "viewbox": viewbox,
        "paths": 0,
        "solid_fills": 0,
        "outlined_fills": 0,
        "gap_seams": 0,
        "color_lines": 0,
        "unique_fills": set(),
        "unique_strokes": set(),
        "tiny_paths": 0,
        "cmd_counts": Counter(),
    }
    # 沿父链补全继承属性（嘻嘻宝的描边色写在 path 上、fill=none 写在 g 上，必须这样数才准）
    parent_map = {child: parent for parent in root.iter() for child in parent}
    for elem in root.iter():
        if _tag(elem) != "path":
            continue
        out["paths"] += 1
        chain = []
        node = elem
        while node is not None:
            chain.append(node)
            node = parent_map.get(node)
        attrs = {}
        for node in reversed(chain):
            for key in ("fill", "stroke", "stroke-width"):
                val = node.get(key)
                if val is not None:
                    attrs[key] = val.strip()
        fill = (attrs.get("fill") or "black").lower()
        stroke = (attrs.get("stroke") or "none").lower()
        width = _num(attrs.get("stroke-width"), 1.0) or 0.0
        d = elem.get("d", "")
        out["cmd_counts"].update(c for c in d if c in "MmLlHhVvCcSsQqTtAaZz")
        if _bbox_area(d) < TINY_AREA or len(d) < 60:
            out["tiny_paths"] += 1
        has_fill, has_stroke = fill not in EMPTY, stroke not in EMPTY
        if has_fill:
            out["unique_fills"].add(fill)
        if has_stroke:
            out["unique_strokes"].add(stroke)
        if has_fill and not has_stroke:
            out["solid_fills"] += 1
        elif has_fill and has_stroke:
            if fill == stroke and width <= SEAM_W_MAX:
                out["gap_seams"] += 1
            else:
                out["outlined_fills"] += 1
        elif has_stroke:
            if fill == stroke and width <= SEAM_W_MAX:
                out["gap_seams"] += 1
            else:
                out["color_lines"] += 1

    out["unique_fills"] = len(out["unique_fills"])
    out["unique_strokes"] = len(out["unique_strokes"])
    out["cmd_counts"] = dict(out["cmd_counts"])
    out["cmd_summary"] = {
        "line": sum(out["cmd_counts"].get(c, 0) for c in "MmLlHhVvZz"),
        "curve": sum(out["cmd_counts"].get(c, 0) for c in "CcSsQqTt"),
        "arc": sum(out["cmd_counts"].get(c, 0) for c in "Aa"),
    }
    return out


def print_table(ours: dict, ref: dict, label: str) -> None:
    rows = [
        ("文件", "file"),
        ("大小 MB", "size_mb"),
        ("笔画总数", "paths"),
        ("独立色块", "solid_fills"),
        ("带描边色块", "outlined_fills"),
        ("补缝描边", "gap_seams"),
        ("彩色细线", "color_lines"),
        ("填充色数", "unique_fills"),
        ("描边色数", "unique_strokes"),
        ("极小碎点", "tiny_paths"),
    ]
    print(f"\n=== {label} ===")
    print(f"{'指标':<12}{'我们':>26}{'嘻嘻宝':>26}")
    print("-" * 64)
    for name, key in rows:
        a, b = str(ours.get(key, "")), str(ref.get(key, ""))
        print(f"{name:<12}{a:>26}{b:>26}")
    for name, sub, key in (("直线命令", "cmd_summary", "line"),
                           ("曲线命令", "cmd_summary", "curve"),
                           ("圆弧命令", "cmd_summary", "arc")):
        print(f"{name:<12}{ours[sub][key]:>26}{ref[sub][key]:>26}")


def write_html(a: str, b: str, dest: Path, label: str) -> None:
    """a/b 是 <img src> 里要写的地址：可以是 file:// 全路径，也可以是同目录文件名。"""
    html = f"""<!doctype html>
<meta charset="utf-8">
<title>v8 对标 · {label}</title>
<style>
body{{margin:0;background:#f4f5f7;font:14px system-ui;color:#222}}
header{{padding:12px 18px;background:#fff;border-bottom:1px solid #ddd;position:sticky;top:0}}
.wrap{{display:flex;gap:12px;padding:12px;align-items:flex-start}}
.panel{{flex:1;background:#fff;border:1px solid #ddd;overflow:auto;max-height:86vh}}
.panel h3{{margin:0;padding:8px 12px;border-bottom:1px solid #eee;position:sticky;top:0;background:#fff}}
img{{width:100%;display:block;image-rendering:auto}}
input{{width:260px}}
</style>
<header>放大倍数：<input id="z" type="range" min="100" max="600" value="100"> <span id="zv">100%</span></header>
<div class="wrap">
  <div class="panel"><h3>我们（v7.33.0 基线）</h3><img src="{a}"></div>
  <div class="panel"><h3>嘻嘻宝（标杆）</h3><img src="{b}"></div>
</div>
<script>
const z=document.getElementById('z'),v=document.getElementById('zv');
z.oninput=()=>{{document.querySelectorAll('img').forEach(i=>i.style.width=(z.value)+'%');v.textContent=z.value+'%';}};
</script>
"""
    dest.write_text(html, encoding="utf-8")
    print(f"对照网页：{dest}")


def main() -> int:
    ap = argparse.ArgumentParser(description="v8.0.0 画质对标评测台")
    ap.add_argument("ours", type=Path, help="我们的 SVG")
    ap.add_argument("ref", type=Path, help="嘻嘻宝的 SVG")
    ap.add_argument("--label", default="对标", help="这组对比的名字")
    ap.add_argument("--json", type=Path, help="把数字写成 JSON")
    ap.add_argument("--html", type=Path, help="生成并排放大对照网页")
    ap.add_argument("--bundle", action="store_true",
                    help="把两份 SVG 拷到网页同目录并改用相对路径，保证预览面板里也能显示")
    args = ap.parse_args()
    ours, ref = analyse(args.ours), analyse(args.ref)
    print_table(ours, ref, args.label)
    if args.json:
        args.json.write_text(json.dumps({"ours": ours, "ref": ref}, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"统计结果：{args.json}")
    if args.html:
        src_a, src_b = args.ours.resolve().as_uri(), args.ref.resolve().as_uri()
        if args.bundle:
            a = args.html.parent / f"{args.html.stem}-我们.svg"
            b = args.html.parent / f"{args.html.stem}-嘻嘻宝.svg"
            shutil.copy2(args.ours, a)
            shutil.copy2(args.ref, b)
            src_a, src_b = a.name, b.name
            print(f"已打包两份 SVG 到网页同目录：{a.name} / {b.name}")
        write_html(src_a, src_b, args.html, args.label)
    return 0


if __name__ == "__main__":
    sys.exit(main())
