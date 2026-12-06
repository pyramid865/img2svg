# -*- coding: utf-8 -*-
"""诊断v2：抗噪的纹理复杂度判据。

把颜色粗化到 32 级/通道再数唯一色（消除 JPEG 噪点误判），
并用相对阈值统计中等梯度占比（平涂漫画梯度两极分化，纹理图中间调多）。
"""
import sys, os, time
import numpy as np
import cv2
sys.path.insert(0, 'F:/DSH-Work/workspace/img2svg')
import linefirst as lf

D = 'C:/Users/ASUS/Desktop/转SVG'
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
    n = sh * sw
    # 粗化到 32 级/通道，抗 JPEG 噪点
    q32 = (small.astype(np.uint16) >> 3)
    code = (q32[:, :, 0].astype(np.int32) << 10) | (q32[:, :, 1].astype(np.int32) << 5) | q32[:, :, 2].astype(np.int32)
    uniq32 = len(np.unique(code))
    # 梯度（加权 OKLab L 空间，数值小）
    gx = cv2.Sobel(L, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(L, cv2.CV_32F, 0, 1, ksize=3)
    g = np.hypot(gx, gy)
    # 平坦区（相对阈值 g<0.15）里的颜色多样性
    flat = g < 0.15
    nf = int(flat.sum())
    uniq_flat = len(np.unique(code[flat])) if nf else 0
    return dict(
        size='%dx%d' % (w, h),
        uniq32=uniq32,
        uniq32_frac=uniq32 / float(n),
        uniq_flat_frac=uniq_flat / max(nf, 1),
        flat_frac=nf / float(n),
        g_mean=float(g.mean()),
        g_mid=float(((g >= 0.10) & (g <= 0.60)).mean()),
        g_hi=float((g > 0.60).mean()),
        g_lo=float((g < 0.10).mean()),
    )

files = [os.path.join(D, x) for x in KEY + EXTRA if os.path.isfile(os.path.join(D, x))]
cols = ['uniq32_frac', 'uniq_flat_frac', 'flat_frac', 'g_mean', 'g_mid', 'g_hi', 'g_lo']
rows = []
t0 = time.time()
for p in files:
    try:
        m = metrics(p); m['name'] = os.path.basename(p); rows.append(m)
        print('%-44s %s' % (m['name'][:44], ' '.join('%s=%.3f' % (c, m[c]) for c in cols)))
    except Exception as e:
        print('FAIL', os.path.basename(p), str(e)[:80])
print('\n%d images in %.1fs' % (len(rows), time.time() - t0))
byname = {r['name']: r for r in rows}
if '2880px-库洛游戏嘉年华-开幕.jpg' in byname and '3072.jpg' in byname:
    print('\n=== 库洛 vs P5 ===')
    for c in cols:
        a = byname['2880px-库洛游戏嘉年华-开幕.jpg'][c]
        b = byname['3072.jpg'][c]
        print('%-14s 库洛=%-9.4f P5=%-9.4f 比值=%.2f' % (c, a, b, a / max(b, 1e-9)))
