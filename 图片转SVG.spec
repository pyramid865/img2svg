# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all

datas = [('C:/Users/ASUS/Documents/deepseek-harness/default-workspace/img2svg/app.ico', '.'), ('C:/Users/ASUS/Documents/deepseek-harness/default-workspace/img2svg/models', 'models')]
binaries = [('C:/Users/ASUS/Documents/deepseek-harness/default-workspace/img2svg/potrace.exe', '.')]
hiddenimports = ['scour.scour', 'enhance', 'cel', 'color', 'regionvec', 'ptr', 'lum', 'aihd', 'detail', 'detail_guided', 'banding', 'cleanup', 'postfilter', 'lines', 'poststraight', 'sketch', 'dnd', 'windnd']
tmp_ret = collect_all('tkinterdnd2')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('vtracer')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('cv2')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('neroued_vectorizer')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('onnxruntime')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]


a = Analysis(
    ['C:/Users/ASUS/Documents/deepseek-harness/default-workspace/img2svg/main.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='图片转SVG',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir='.imgsvg_tmp',
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['C:/Users/ASUS/Documents/deepseek-harness/default-workspace/img2svg/app.ico'],
    manifest='C:/Users/ASUS/Documents/deepseek-harness/default-workspace/img2svg/app.manifest',
)
