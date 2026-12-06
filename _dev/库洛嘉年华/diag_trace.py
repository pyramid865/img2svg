# -*- coding: utf-8 -*-
"""诊断：只对已量化色块图换 vtracer 参数，看细节保留差异。"""
import sys,time,os,io,tempfile
import numpy as np,cv2
from PIL import Image
sys.path.insert(0,'F:/DSH-Work/workspace/img2svg')
import linefirst as lf, core

src=r'C:/Users/ASUS/Desktop/转SVG/2880px-库洛游戏嘉年华-开幕.jpg'
out=r'F:/DSH-Work/workspace/img2svg/_dev/库洛嘉年华'
rgb=lf._load_rgb(src)
oh,ow=rgb.shape[:2]
ww=min(ow,lf.MAX_WORK_W)
sc=ww/float(ow)
work=cv2.resize(rgb,(ww,int(round(oh*sc))),interpolation=cv2.INTER_AREA)

# 复用已量化的色块图（从诊断脚本存的文件读，避免重算）
q=Image.open(os.path.join(out,'q_smooth_on.png'))
# 注意 q 图被缩放过，需要恢复原尺寸
fill=np.array(q.resize((work.shape[1],work.shape[0]),Image.LANCZOS))
h,w=fill.shape[:2]
print('fill',w,h)

variants=[
 ('base',dict()),
 ('poly',dict(mode='polygon')),
 ('ld8',dict(layer_difference=8)),
 ('speckle2',dict(filter_speckle=2)),
 ('corner40',dict(corner_threshold=40)),
 ('len2',dict(length_threshold=2.0)),
 ('combo',dict(layer_difference=8,filter_speckle=2,corner_threshold=40,length_threshold=2.0)),
]
tmp=tempfile.mkdtemp()
png=os.path.join(tmp,'f.png')
Image.fromarray(fill).save(png,'PNG',compress_level=1)
for name,over in variants:
    kw=core._ref_kwargs(core.Settings(mode=core.MODE_REF))
    kw.update(over)
    raw=os.path.join(tmp,name+'.svg')
    t=time.time()
    try:
        core._vtrace(png,raw,**kw)
        s=io.open(raw,encoding='utf-8').read()
        import re
        np_=len(re.findall(r'<path\b',s))
        print('%-10s path=%6d size=%7dKB %.1fs'%(name,np_,os.path.getsize(raw)//1024,time.time()-t))
        # 复制供渲染
        import shutil
        shutil.copy(raw,os.path.join(out,'vt_'+name+'.svg'))
    except Exception as e:
        print(name,'FAIL',str(e)[:100])
