# -*- coding: utf-8 -*-
"""诊断：找「按图自动选色数」的判据。

对一批测试图算一组快速指标，看哪个指标能把「纹理爆炸图（库洛，需升档）」
和「平涂漫画（P5，56档够）」分开。只做采样统计，不描摹、不写 SVG。
"""
import sys, os, glob, time
import numpy as np
import cv2
sys.path.insert(0, 'F:/DSH-Work/workspace/img2svg')
import linefirst as lf

D = 'C:/Users/ASUS/Desktop/转SVG'

# 明确要盯住的两张 + 一批常见测试图
KEY = ['2880px-库洛游戏嘉年华-开幕.jpg', '3072.jpg']
EXTRA = [
    '63058f55174b337fccdafd256e486278.png',
    '6da2f17e6df542ae864cc97fa08620ef.png',
    '101.jpg', '177.jpg', '93.jpg',
    '65de10ebbbbb688fed4fc7ccc422e246.jpg',
    '913770c68e22250617bd98ca0530736e.jpg',
    '4b73efc79f83daf9bd9eb100fbfbbde0.jpg',
    '33df265cf8a7daa843879e3cce9ca09a.jpeg',
    '9cee253b1b62917ebee27cb3a8f64f16.jpg',
    '0e6177161b49de025287ef6b06a16e7c.png',
]

def metrics(path, sw=640):
    rgb = lf._load_rgb(path)
    h, w = rgb.shape[:2]
    sh = max(1, int(round(h * sw / float(w))))
    small = cv2.resize(rgb, (sw, sh), interpolation=cv2.INTER_AREA)
    lab = lf._oklab_w(small)
    L = lab[:, 0].reshape(sh, sw).astype(np.float32)

    # 高频能量：原亮度 - 轻模糊
    blur = cv2.GaussianBlur(L, (0, 0), 1.2)
    hf = np.abs(L - blur)
    # 梯度
    gx = cv2.Sobel(L, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(L, cv2.CV_32F, 0, 1, ksize=3)
    g = np.hypot(gx, gy)

    # 唯一色数（采样 640x? 全量）
    uniq = len(np.unique(small.reshape(-1, 3), axis=0))
    n = sh * sw
    # 亮度直方图熵
    hist = np.bincount(np.clip((L * 40).astype(np.int32), 0, 255).ravel(), minlength=256).astype(np.float64)
    hist /= hist.sum()
    ent = -np.sum(hist * np.log2(hist + 1e-12))

    return dict(
        size='%dx%d' % (w, h),
        uniq=uniq,
        uniq_frac=uniq / float(n),
        entropy=float(ent),
        hf_mean=float(hf.mean()),
        hf_p90=float(np.percentile(hf, 90)),
        hf_gt2=float((hf > 2.0).mean()),
        grad_mean=float(g.mean()),
        grad_gt8=float((g > 8).mean()),
        grad_gt15=float((g > 15).mean()),
        mid_grad=float(((g > 4) & (g < 20)).mean()),
        Lstd=float(L.std()),
    )

files = []
for name in KEY + EXTRA:
    p = os.path.join(D, name)
    if os.path.isfile(p):
        files.append(p)
    else:
        print('MISS', name)

cols = ['size', 'uniq', 'uniq_frac', 'entropy', 'hf_mean', 'hf_p90',
        'hf_gt2', 'grad_mean', 'grad_gt8', 'grad_gt15', 'mid_grad', 'Lstd']
rows = []
t0 = time.time()
for p in files:
    try:
        m = metrics(p)
        m['name'] = os.path.basename(p)
        rows.append(m)
        print('%-46s %s' % (m['name'][:46], ' '.join('%s=%.3f' % (c, m[c]) for c in cols[2:])))
    except Exception as e:
        print('FAIL', os.path.basename(p), str(e)[:80])
print('\n%d images in %.1fs' % (len(rows), time.time() - t0))

# 输出关键两图的指标差值，便于定阈值
byname = {r['name']: r for r in rows}
if '2880px-库洛游戏嘉年华-开幕.jpg' in byname and '3072.jpg' in byname:
    print('\n=== 库洛 vs P5 关键指标 ===')
    for c in cols[2:]:
        a = byname['2880px-库洛游戏嘉年华-开幕.jpg'][c]
        b = byname['3072.jpg'][c]
        print('%-12s 库洛=%-10.4f P5=%-10.4f 比值=%.2f' % (c, a, b, a / max(b, 1e-9)))
