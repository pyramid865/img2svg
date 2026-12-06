# -*- coding: utf-8 -*-
"""把历史对比脚本里画标题的默认字体换成中文字体（默认字体画不出中文=方块）。"""
import re
from pathlib import Path

D = Path(r"F:/DSH-Work/workspace/img2svg/_dev")
FILES = [
    "v8_stage_c/render_auto_lc.py",
    "v8_stage_c/render_auto_p5.py",
    "v8_stage_c/render_compare.py",
    "v8_stage_c/render_compare_lc.py",
    "v8_stage_c/render_face_lc.py",
    "v8_stage_c/render_final_lc.py",
    "v8_stage_c/render_final_p5.py",
    "v8_stage_d/verify_regression.py",
    "v8_truth/render_final.py",
]

HEADER = 34
for rel in FILES:
    p = D / rel
    s = p.read_text(encoding="utf-8")
    if "_CN_FONT" in s:
        print("skip", rel)
        continue
    # 1) 补 import
    s = s.replace("from PIL import Image, ImageDraw",
                  "from PIL import Image, ImageDraw, ImageFont", 1)
    # 2) 插入字体常量（放在 import 之后）
    m = re.search(r"^import resvg_py$", s, re.M)
    inset = ('_CN_FONT = ImageFont.truetype("C:/Windows/Fonts/msyhbd.ttc", 18)\n')
    if m:
        s = s[:m.end()] + "\n" + inset + s[m.end():]
    else:
        s = inset + s
    # 3) 标题绘制加 font=
    s = re.sub(r'd(raw|)\.text\(\(i ?\* ?(OUT|OUT_SIZE) ?\+ ?6, ?(9|6)\), (name|label), fill="black"\)',
               r'd\1.text((i * \2 + 8, 6), \4, fill="#1a1a1a", font=_CN_FONT)', s)
    p.write_text(s, encoding="utf-8")
    print("patched", rel)
