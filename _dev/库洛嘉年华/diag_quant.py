# -*- coding: utf-8 -*-
"""诊断：量化阶段哪个环节在吃细节（只出彩色块图，不描摹）。"""
import sys,time,os
import numpy as np, cv2
from PIL import Image
sys.path.insert(0,'F:/DSH-Work/workspace/img2svg')
import linefirst as lf

src=r'C:/Users/ASUS/Desktop/转SVG/2880px-库洛游戏嘉年华-开幕.jpg'
out=r'F:/DSH-Work/workspace/img2svg/_dev/库洛嘉年华'
rgb=lf._load_rgb(src)
h,w=rgb.shape[:2]
print('原图',w,h)

def save(name,fill):
    p=os.path.join(out,name)
    Image.fromarray(fill).resize((1440,int(1440*h/w)),Image.LANCZOS).save(p)
    print('  saved',name)

# 工作分辨率跟随 v7.32.0
scale=min(1.0, lf.MAX_WORK_W/w)
if scale<1.0:
    rgb=cv2.resize(rgb,(lf.MAX_WORK_W,int(h*scale)),interpolation=cv2.INTER_AREA)
h,w=rgb.shape[:2]
print('工作',w,h)

t=time.time()
for iters in (0,3):
    lf.MODE_CLEAN_ITERS=iters
    fill,n=lf.posterize(rgb)
    print('MODE_CLEAN_ITERS=%d -> 色数 %d, %.1fs'%(iters,n,time.time()-t))
    save('q_clean%d.png'%iters,fill)

# 白点清理前后
lf.MODE_CLEAN_ITERS=3
fill,_=lf.posterize(rgb)
out2,changed=lf.strip_isolated_bright(fill)
print('白点清理改动像素',changed)
save('q_dewhite_off.png',fill)
save('q_dewhite_on.png',out2)

# 边界顺滑前后
out3,touched,changed=lf.smooth_color_edges(fill)
print('边界顺滑 触碰',touched,'实际改动',changed)
save('q_smooth_off.png',fill)
save('q_smooth_on.png',out3)
