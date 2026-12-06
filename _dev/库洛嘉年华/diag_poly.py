# -*- coding: utf-8 -*-
"""精确对比 spline vs polygon：用原始量化色块图，不经过PNG缩放。"""
import sys,time,os,io,tempfile,re
import numpy as np,cv2
from PIL import Image
sys.path.insert(0,'F:/DSH-Work/workspace/img2svg')
import linefirst as lf, core

src=r'C:/Users/ASUS/Desktop/转SVG/2880px-库洛游戏嘉年华-开幕.jpg'
out=r'F:/DSH-Work/workspace/img2svg/_dev/库洛嘉年华'
rgb=lf._load_rgb(src)
oh,ow=rgb.shape[:2]
ww=min(ow,lf.MAX_WORK_W); sc=ww/float(ow)
work=cv2.resize(rgb,(ww,int(round(oh*sc))),interpolation=cv2.INTER_AREA)
print('生成精确色块图...')
t=time.time()
fill,n=lf.posterize(work)
fill,de=lf.strip_isolated_bright(fill)
fill,_a,_b=lf.smooth_color_edges(fill)
print('量化完成 %d色 %.1fs'%(n,time.time()-t))

# 保存精确色块图供后续使用
Image.fromarray(fill).save(os.path.join(out,'fill_exact.png'),'PNG',compress_level=1)

tmp=tempfile.mkdtemp()
png=os.path.join(tmp,'f.png'); Image.fromarray(fill).save(png,'PNG',compress_level=1)
for name,over in [('spline',dict()),('poly',dict(mode='polygon'))]:
    kw=core._ref_kwargs(core.Settings(mode=core.MODE_REF)); kw.update(over)
    raw=os.path.join(tmp,name+'.svg'); t=time.time()
    core._vtrace(png,raw,**kw)
    s=io.open(raw,encoding='utf-8').read()
    import shutil; shutil.copy(raw,os.path.join(out,'exact_'+name+'.svg'))
    print('%-8s path=%d size=%dKB %.1fs'%(name,len(re.findall(r'<path\b',s)),os.path.getsize(raw)//1024,time.time()-t))
