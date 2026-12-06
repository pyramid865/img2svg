# -*- coding: utf-8 -*-
"""诊断：色数对库洛图画质的影响（只量化，出彩色块图对比）。"""
import sys,time,os
import numpy as np,cv2
from PIL import Image
sys.path.insert(0,'F:/DSH-Work/workspace/img2svg')
import linefirst as lf

src=r'C:/Users/ASUS/Desktop/转SVG/2880px-库洛游戏嘉年华-开幕.jpg'
out=r'F:/DSH-Work/workspace/img2svg/_dev/库洛嘉年华'
rgb=lf._load_rgb(src); oh,ow=rgb.shape[:2]
ww=min(ow,lf.MAX_WORK_W); sc=ww/float(ow)
work=cv2.resize(rgb,(ww,int(round(oh*sc))),interpolation=cv2.INTER_AREA)

for bands,detail in [(56,18),(96,24),(144,32),(192,40)]:
    lf.BANDS=bands; lf.BANDS_DETAIL=detail
    lf.MODE_CLEAN_ITERS=3
    t=time.time()
    fill,n=lf.posterize(work)
    print('BANDS=%d DETAIL=%d -> %d色 %.1fs'%(bands,detail,n,time.time()-t))
    Image.fromarray(fill).resize((1440,int(1440*work.shape[0]/work.shape[1])),Image.LANCZOS).save(
        os.path.join(out,'bands_%d.png'%bands))
