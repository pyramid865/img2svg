# -*- coding: utf-8 -*-
"""诊断：自动升档后的提速方案。测 120档spline / 144档polygon 的耗时与画质。"""
import sys, time, os
sys.path.insert(0, 'F:/DSH-Work/workspace/img2svg')
import linefirst as lf, core

SRC = r'C:/Users/ASUS/Desktop/转SVG/2880px-库洛游戏嘉年华-开幕.jpg'
OUT = r'F:/DSH-Work/workspace/img2svg/_dev/库洛嘉年华'
VARIANT = os.environ.get('SPEED_VARIANT', '120spline')

if VARIANT == '120spline':
    lf.BANDS, lf.BANDS_DETAIL = 120, 28
elif VARIANT == '144poly':
    lf.BANDS, lf.BANDS_DETAIL = 144, 32
    _orig = core._ref_kwargs
    def _patched(s):
        kw = _orig(s)
        kw['mode'] = 'polygon'
        return kw
    core._ref_kwargs = _patched

dst = os.path.join(OUT, 'speed_%s.svg' % VARIANT)
t0 = time.time()
r = lf.trace(SRC, dst)
print('VARIANT', VARIANT)
print('seconds', round(time.time() - t0, 1), 'colors', r.get('colors'), 'paths', r.get('paths'))
print('bytes', os.path.getsize(dst))
