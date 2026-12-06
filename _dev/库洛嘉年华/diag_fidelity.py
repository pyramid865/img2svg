# -*- coding: utf-8 -*-
"""决定性实验：当前描摹参数 vs 保真参数，同一张精确量化色块图。

只改 vtracer 描摹参数，不动量化，看小细节（发丝/睫毛/细线）能否保住。
"""
import sys, time, os, io, re, tempfile, shutil
import numpy as np, cv2
from PIL import Image
sys.path.insert(0, 'F:/DSH-Work/workspace/img2svg')
import linefirst as lf, core

SRC = r'C:/Users/ASUS/Desktop/转SVG/2880px-库洛游戏嘉年华-开幕.jpg'
OUT = r'F:/DSH-Work/workspace/img2svg/_dev/库洛嘉年华'

rgb = lf._load_rgb(SRC)
oh, ow = rgb.shape[:2]
ww = min(ow, lf.MAX_WORK_W); sc = ww / float(ow)
work = cv2.resize(rgb, (ww, int(round(oh * sc))), interpolation=cv2.INTER_AREA)

# 用新版自动判定的档位（库洛=144/32）
bands, detail, score, why = lf.auto_bands(rgb)
print('auto_bands -> %d/%d score=%.4f' % (bands, detail, score))

t = time.time()
fill, n = lf.posterize(work, bands=bands, detail=detail)
fill, _ = lf.strip_isolated_bright(fill)
fill, _, _ = lf.smooth_color_edges(fill)
print('量化完成 %d色 %.1fs' % (n, time.time() - t))

variants = [
    ('current', dict()),  # 当前：filter_speckle=4, corner=62, length=3.4, spline
    ('fidelity', dict(filter_speckle=1, layer_difference=2,
                      corner_threshold=45, length_threshold=2.0)),
    ('fid_poly', dict(filter_speckle=1, layer_difference=2,
                      corner_threshold=45, length_threshold=2.0,
                      mode='polygon')),
]

tmp = tempfile.mkdtemp()
png = os.path.join(tmp, 'f.png')
Image.fromarray(fill).save(png, 'PNG', compress_level=1)

for name, over in variants:
    kw = core._ref_kwargs(core.Settings(mode=core.MODE_REF))
    kw.update(over)
    raw = os.path.join(tmp, name + '.svg')
    t = time.time()
    try:
        core._vtrace(png, raw, **kw)
        s = io.open(raw, encoding='utf-8').read()
        npth = len(re.findall(r'<path\b', s))
        mcmd = s.count('M')
        sec = time.time() - t
        shutil.copy(raw, os.path.join(OUT, 'fid_' + name + '.svg'))
        print('%-10s path=%6d 子路径=%6d %7dKB %.1fs' % (
            name, npth, mcmd, os.path.getsize(raw) // 1024, sec))
    except Exception as e:
        print(name, 'FAIL', str(e)[:120])
