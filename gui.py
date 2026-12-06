"""Tkinter GUI: drop images, convert, open results."""

from __future__ import annotations

import os
import io
import queue
import ctypes
import struct
import threading
import time
import re
import math
import traceback
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import core
import dnd
from PIL import Image, ImageTk

_LINE_TAG = getattr(core, "BUILD_LINE_TAG", "")
APP_TITLE = ("图片转 SVG " + core.APP_VERSION
             + ((" · " + _LINE_TAG) if _LINE_TAG else ""))
APP_SUB = getattr(core, "BUILD_LINE_DESC", "") or "AI 高清 · 自动识别图片类型 · 自动最佳参数 · 打印版画"

# Test-build engine switch.  qq3d 是保真还原引擎（预量化 + 色板吸附），
# 作为测试版默认；其余引擎保留用于左右对照。
ENGINE_CHOICES = (
    ("自动识别图片类型（推荐）", core.MODE_AUTO),
    ("保真还原 · qq3d 同款", core.MODE_QQ3D),
    ("丝状顺滑 · 对标嘻嘻宝（v7.0）", core.MODE_SILK),
    ("大色块背景 · 干净无碎斑（深红/渐变背景推荐）", core.MODE_SILK_CLEAN),
    ("可打印 · 按线宽清碎区（Lumina 叠色打印推荐）", core.MODE_SILK_PRINT),
    ("几何化重绘 · 长圆弧大色块（实验）", core.MODE_GEOM),
    ("准色平涂 · 完整线条无黑块（v7.16 自研，默认推荐）", core.MODE_FUSION),
    ("平涂长弧 · 嘻嘻宝风格（v7.17 自研，手动选）", core.MODE_FLATSTYLE),
    ("顺滑优先 · 合并小色块（v7.18 自研，牺牲细节换顺滑）", core.MODE_SILKY),
    ("嘻嘻宝平涂 · 硬边78色（v7.18.1 自研｜复杂图会丢细节）", core.MODE_XIXI),
    ("追平嘻嘻宝 · v8 重写引擎（自动圆弧+干净色板｜实验）", core.MODE_V8),
    ("画质优先 · v9 保真描摹（五官/线条全保留，对齐嘻嘻宝）", core.MODE_V9),
    ("少色设计稿 · 卡片/赛璐璐专用（v8.1 自研｜自动识别时自动切换）", core.MODE_CARD),
    ("区域分割重绘 · 4×画布脸更干净（v7.17.5｜色准略降、慢）", core.MODE_SEGREGION),
    ("脸部干净 · CNN 识别平滑区重取主色（v7.17.4 可选）", core.MODE_FACE_CLEAN),
    ("CNN 线稿 · 色块边界+识别墨线分层描边（v7.17.9 中心线·体积小 1/3）", core.MODE_LINENET),
    ("平滑色带 · 高清化+阴影自然（v7.11）", core.MODE_BANDS),
    ("平滑大色块 · 消色斑碎线+保阴影（v7.9.0）", core.MODE_SMOOTH),
    ("高细节混合 · 墨线统一+长曲线（v7.7.0）", core.MODE_HYBRID),
    ("高清 · vtracer（旧默认）", core.MODE_LUMINA),
    ("线条层 · 自研形态学描线（无需模型）", core.MODE_AI_LINE),
    ("自研分层（细线优化）", core.MODE_OWN),
    ("自研 · 实验原引擎", core.MODE_OWN_LAB),
)
ENGINE_MODES = dict(ENGINE_CHOICES)

# 保真引擎的「色块干净度」：越大片越接近 qq3d 的干净大色块，
# 越细越保留微小细节（但皮肤/渐变上会出现碎斑）。
PROFILE_CHOICES = (
    ("干净大块（qq3d 风格）", "clean"),
    ("均衡", "balanced"),
    ("精细保细节", "detail"),
)
PROFILE_MODES = dict(PROFILE_CHOICES)

# 边缘顺滑：把 vtracer 追随像素阶梯的短曲线重拟合成顺滑长曲线。
EDGE_CHOICES = (
    ("顺滑（推荐）", "normal"),
    ("轻度顺滑", "soft"),
    ("强顺滑", "strong"),
    ("关闭", "off"),
)
EDGE_MODES = dict(EDGE_CHOICES)

# v7.19.0 平涂浓度：同一材质上的明暗台阶并成一块平色，色块更大更干净。
FLAT_CHOICES = (
    ("关闭 · 原样 170 色（最保真）", "off"),
    ("轻 · 并最近色阶（约 105 色）", "light"),
    ("中 · 大色块（约 70 色，推荐）", "medium"),
    ("强 · 更平（约 40 色，细节会少）", "strong"),
)
FLAT_MODES = dict(FLAT_CHOICES)

# 保真高清化：先补足原图模糊处，再用高清图描摹（SVG 显示尺寸仍保持原图）。
# 与旧的「AI 高清」不同，这里不会改变原图已有的清晰度与颜色。


def build_settings(opts: dict) -> "core.Settings":
    """Pure Settings builder shared by the GUI and the GUI/CLI parity test.

    opts accepts either GUI labels (Chinese) or raw mode strings.
    ``explicit`` lists the Settings fields the user actually changed; only those
    override the auto-mode classifier preset.
    """
    mode = opts.get("mode", "")
    mode = ENGINE_MODES.get(mode, mode if mode in ENGINE_MODES.values() else core.MODE_LUMINA)
    hd = str(opts.get("hd", "2"))
    if hd not in ("2", "3", "0"):
        hd = "2"
    return core.Settings(
        mode=mode,
        colors=int(opts.get("colors", 256)),
        profile=PROFILE_MODES.get(opts.get("profile", ""), "clean"),
        edge_smooth=EDGE_MODES.get(opts.get("edge", ""), "normal"),
        faithful_hd=(hd != "0"),
        hd_scale=float(hd) if hd != "0" else 2.0,
        hd=True,
        self_line=bool(opts.get("self_line", False)),
        ai_line=bool(opts.get("ai_line", False)),
        print_mm=float(opts.get("print_mm", 0.0) or 0.0),
        line_mm=float(opts.get("line_mm", 0.42) or 0.42),
        geom_colors=int(opts.get("geom_colors", 128) or 128),
        geom_tol=float(opts.get("geom_tol", 2.0) or 2.0),
        geom_expand=float(opts.get("geom_expand", 1.0) or 1.0),
        geom_seam=float(opts.get("geom_seam", 0.8) or 0.8),
        silk_colors=int(opts.get("silk_colors", 128) or 128),
        silk_chord=float(opts.get("silk_chord", 4.5) or 4.5),
        silk_tol=float(opts.get("silk_tol", 1.2) or 1.2),
        silk_smooth=float(opts.get("silk_smooth", 0.8) or 0.8),
        silk_rare=float(opts.get("silk_rare", 0.001) if opts.get("silk_rare") is not None else 0.001),
        silk_fit=str(opts.get("silk_fit", "chord") or "chord"),
        silk_contrast_de=float(opts.get("silk_contrast_de", 0.0) or 0.0),
        silk_contrast_area=float(opts.get("silk_contrast_area", 8.0) or 8.0),
        silk_print_mm=float(opts.get("silk_print_mm", 0.0) or 0.0),
        silk_print_scale=float(opts.get("silk_print_scale", 1.0) or 1.0),
        silk_band_sigma=float(opts.get("silk_band_sigma", 0.0) or 0.0),
        flat_level=FLAT_MODES.get(opts.get("flat", ""), str(opts.get("flat", "off"))),
        seamless=bool(opts.get("seamless", True)),
        explicit=tuple(sorted(set(opts.get("explicit", ())))),
    ).normalised()

FONT = ("Microsoft YaHei UI", 9)
FONT_S = ("Microsoft YaHei UI", 8)
FONT_B = ("Microsoft YaHei UI", 9, "bold")
FONT_T = ("Microsoft YaHei UI", 15, "bold")

BG = "#f3f1ee"
CARD = "#ffffff"
BORDER = "#dcd7d0"
ACCENT = "#e2601b"
ACCENT_D = "#c44f10"
TEXT = "#2b2724"
MUTED = "#8d857c"

LOG_PATH = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "img2svg.log")
CONF_PATH = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "img2svg_config.json")


def _load_conf() -> dict:
    try:
        import json

        with open(CONF_PATH, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _save_conf(**kw) -> None:
    try:
        import json

        data = _load_conf()
        data.update({k: v for k, v in kw.items() if v is not None})
        with open(CONF_PATH, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
    except Exception:  # noqa: BLE001
        pass


def _parse_mm(value: str, default: float, label: str) -> tuple[float | None, str | None]:
    """Parse an optional millimetre field. Empty -> default; bad -> (None, error)."""
    t = (value or "").strip()
    if not t:
        return default, None
    try:
        v = float(t)
    except (TypeError, ValueError):
        return None, "%s 必须是数字（例如 200 或 0.42），留空表示不启用。" % label
    if not math.isfinite(v) or v <= 0:
        return None, "%s 必须是大于 0 的有限数字，留空表示不启用。" % label
    return v, None


def _log(text: str) -> None:
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as fh:
            fh.write("[%s] %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), text))
    except Exception:  # noqa: BLE001
        pass


def _is_admin() -> bool:
    try:
        import ctypes

        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:  # noqa: BLE001
        return False


def _set_window_icon(root) -> None:
    """Window / taskbar icon.

    Without this the title bar and taskbar show the generic Tk feather even
    though the exe itself carries the app icon.
    """
    import sys
    try:
        base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
        ico = os.path.join(base, "app.ico")
        if os.path.exists(ico):
            root.iconbitmap(default=ico)
            return
        ico = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.ico")
        if os.path.exists(ico):
            root.iconbitmap(default=ico)
    except Exception:  # noqa: BLE001
        pass


def _dpi_aware() -> None:
    try:
        import ctypes

        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:  # noqa: BLE001
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:  # noqa: BLE001
        pass


# v7.5.4 / 审计 F-07: 旧表是「各阶段名义占比」，配合 _poll 的 max() 会让
# 后出现的低值阶段永远推不动（lumina 卡 35%，qq3d/geom/silk/wrap 全程 0%）。
# 改成「累计上界」并补齐各引擎的阶段文案，进度条单调递增。
_STAGE_WORDS = (
    ("读取", 0.05), ("识别", 0.08),
    ("AI 高清", 0.30), ("保真高清", 0.30), ("高清", 0.30),
    ("封装原图", 0.35), ("几何化", 0.35), ("保真还原", 0.35),
    ("线稿", 0.50), ("描摹", 0.65), ("vtracer", 0.72), ("potrace", 0.72),
    ("补回", 0.80), ("补缝", 0.80), ("拉直", 0.86), ("清理", 0.90),
    ("完成", 0.95),
)


def _conf_int(conf, key, default=None, lo=None, hi=None):
    """容错读取配置整数：坏值（'auto' / null / 空串 / NaN）一律回退。

    旧版 _place() 直接 int(conf['w'])，配置文件被写坏就启动即崩、且下次
    仍读同一份坏配置 —— 永久无法启动。审计 F-09。
    """
    try:
        v = int(float(conf.get(key)))
    except (TypeError, ValueError):
        return default
    if lo is not None and v < lo:
        return default
    if hi is not None and v > hi:
        return default
    return v


THUMB = 120          # 已完成区横向列表的缩略图边长（px）
# v7.24.1：用户反馈"缩略图再大点"，待转换区放大到 380x420。
# 注意本机有 DPI 缩放：旧值 300x330；更早试过 420 高度会把整张卡片撑出窗口、
# 导致下方文件名看不见。420 是配合窗口高度重新取的稳妥值（截图实测文件名仍可见）。
# 每次只转 1 张，待转换区有整栏空间，可以给足。
THUMB_PENDING = 380
THUMB_PENDING_H = 420
MAX_PENDING = 1      # 硬性单张上限：避免连续多张转换时内存/主线程堆积导致卡死


def _cover_image(im: "Image.Image", size) -> "Image.Image":
    """Fit *im* entirely inside a box (contain), centered on white.

    ``size`` is either a square int or a ``(width, height)`` tuple.  Previously
    this used "cover" which cropped tall/wide images so the top and bottom got
    cut off.  Different source ratios now all show fully.
    """
    if isinstance(size, (tuple, list)):
        bw, bh = int(size[0]), int(size[1])
    else:
        bw = bh = int(size)
    im = im.convert("RGB")
    w, h = im.size
    if w == 0 or h == 0:
        return Image.new("RGB", (bw, bh), "#ece7e0")
    s = min(bw / w, bh / h)
    nw, nh = max(1, int(w * s)), max(1, int(h * s))
    im = im.resize((nw, nh), Image.LANCZOS)
    canvas = Image.new("RGB", (bw, bh), "#ffffff")
    canvas.paste(im, ((bw - nw) // 2, (bh - nh) // 2))
    return canvas


def _placeholder_thumb(size: int) -> "Image.Image":
    im = Image.new("RGB", (size, size), "#ece7e0")
    return im


class _Gallery:
    """Scrollable thumbnail-card list used for both 待转换 and 已完成."""

    def __init__(self, master, app, kind, on_select, on_context=None, on_dbl=None,
                 empty_text=None):
        self.app = app
        self.kind = kind
        self.big = (kind == "pending")   # 单张大图预览 + 文件名移到下方
        self.on_select = on_select
        self.on_context = on_context
        self.on_dbl = on_dbl
        self.items = []          # each: {path, thumb, row, title_lbl, plain_title}
        self.sel = -1
        self.frame = tk.Frame(master, bg=CARD)
        self.frame.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        self.canvas = tk.Canvas(self.frame, bg="#fbfaf9" if kind == "pending" else "#f7fbf7",
                                highlightthickness=0, bd=0)
        self.sb = ttk.Scrollbar(self.frame, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.sb.set)
        self.sb.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=self.canvas["bg"])
        self.win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", self._on_inner)
        self.canvas.bind("<Configure>", self._on_canvas)
        self.canvas.bind("<MouseWheel>", self._on_wheel)
        # 空状态提示：把「把图片拖进来」的提示放到面板里（顶部的拖入区已移除）
        self.empty_text = empty_text
        self.empty_lbl = None
        if empty_text:
            self.empty_lbl = tk.Label(self.frame, text=empty_text, bg=CARD, fg=MUTED,
                                      font=FONT, justify="center")
            self.empty_lbl.place(relx=0.5, rely=0.5, anchor="center")
        self._refresh_empty()

    def _on_inner(self, _e):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas(self, e):
        self.canvas.itemconfig(self.win, width=e.width)

    def _on_wheel(self, e):
        # Windows: e.delta = ±120 的倍数（上正下负）；X11: Button-4=上 / Button-5=下。
        d = int(getattr(e, "delta", 0) or 0)
        if d:
            n = max(1, abs(d) // 120) if abs(d) >= 120 else 3
            step = -1 if d > 0 else 1
        else:
            num = int(getattr(e, "num", 0) or 0)
            if num == 4:
                step, n = -1, 3
            elif num == 5:
                step, n = 1, 3
            else:
                return
        self.canvas.yview_scroll(step * n, "units")

    def _refresh_empty(self):
        """Show the empty-state hint only when there are no cards."""
        if self.empty_lbl is None:
            return
        if self.items:
            self.empty_lbl.place_forget()
        else:
            self.empty_lbl.place(relx=0.5, rely=0.5, anchor="center")

    def add(self, path, thumb, title, sub, badge=None):
        idx = len(self.items)
        row = tk.Frame(self.inner, bg=CARD)
        if self.big:
            bw, bh = THUMB_PENDING, THUMB_PENDING_H
        else:
            bw = bh = THUMB
        cv = tk.Canvas(row, width=bw, height=bh, bg="#ffffff",
                       highlightthickness=0, bd=0)
        if thumb is not None:
            cv.create_image(bw // 2, bh // 2, image=thumb, anchor="center")
        txt = tk.Frame(row, bg=CARD)

        if self.big:
            # v7.5.2: 单张大图上下布局。缩略图在上独占整行，文件名在下方
            # 独占整行（宽度跟卡片一样），长哈希名不会再被挤掉半截。
            cv.pack(side="top", pady=(10, 6))
            txt.pack(side="top", fill="x", padx=10, pady=(0, 10))
            wrap = THUMB_PENDING + 120
            # 图片居中，文字也居中，避免「图在中间、字贴左边缘」的错位
            _anchor, _justify, _side = "center", "center", "center"
        else:
            cv.grid(row=0, column=0, padx=8, pady=8)
            txt.grid(row=0, column=1, sticky="w", padx=(0, 8), pady=8)
            row.grid_columnconfigure(1, weight=1)
            wrap = 260
            _anchor, _justify, _side = "w", "left", "w"

        title_lbl = tk.Label(txt, text=title, bg=CARD, fg=TEXT, font=FONT_B,
                             anchor=_anchor, wraplength=wrap, justify=_justify)
        title_lbl.pack(anchor=_side, fill="x")
        tk.Label(txt, text=sub, bg=CARD, fg=MUTED, font=FONT_S, anchor=_anchor,
                 wraplength=wrap, justify=_justify).pack(anchor=_side, fill="x")
        if badge:
            tk.Label(txt, text=badge, bg="#fdf3ec", fg=ACCENT_D, font=FONT_S,
                     anchor=_anchor, wraplength=wrap,
                     justify=_justify).pack(anchor=_side, fill="x")
        # v7.5.1: Tk 事件不冒泡，只绑 (row, cv, txt, title_lbl) 会让点在
        # sub / badge 这些子 Label 上的右键石沉大海。递归绑到每一个后代控件。
        widgets = [row]

        def _collect(w):
            for child in w.winfo_children():
                widgets.append(child)
                _collect(child)

        _collect(row)
        # 绑定 row 对象而不是 idx —— 事件触发时反查当前位置。
        for w in widgets:
            w.bind("<Button-1>", lambda _e, r=row: self._select(self._index_of(r)))
            if self.on_context:
                w.bind("<Button-3>",
                       lambda e, r=row: self.on_context(e, self._index_of(r)))
            if self.on_dbl:
                w.bind("<Double-Button-1>",
                       lambda _e, r=row: self.on_dbl(self._index_of(r)))
            w.bind("<Enter>", lambda _e, r=row: self._hover(r, True))
            w.bind("<Leave>", lambda _e, r=row: self._hover(r, False))
            # v7.24.1：滚轮 bug 修复。Tk 的滚轮事件不冒泡，原来只绑在外层
            # self.canvas 上，鼠标停在缩略图卡片（子 Canvas/Label）上就滑不动，
            # 只有停在空白处才有用。这里跟点击/右键一样递归绑到每个子控件。
            w.bind("<MouseWheel>", self._on_wheel)
            w.bind("<Button-4>", self._on_wheel)   # X11 滚轮上
            w.bind("<Button-5>", self._on_wheel)   # X11 滚轮下
        row.pack(fill="x", pady=3, padx=4)
        self.items.append({"path": path, "thumb": thumb, "row": row,
                           "title_lbl": title_lbl, "plain_title": title})
        self._refresh_empty()

    def _index_of(self, row) -> int:
        """按 row 对象反查当前下标。审计 F-05：把 idx 烤进 lambda 后，
        remove_at() 会让后面所有卡片的实际位置前移，右键复制错文件。"""
        for i, it in enumerate(self.items):
            if it["row"] is row:
                return i
        return -1

    def _select(self, idx):
        if 0 <= idx < len(self.items):
            self.sel = idx
            self._highlight()
            self.on_select(idx)

    def _highlight(self):
        # 递归到所有后代：旧版只改直接子控件，txt Frame 里的标题/副标题/
        # 徽章 Label 仍是白底，看起来「只选中了一半」。审计 F-12。
        def _walk(w):
            yield w
            for c in w.winfo_children():
                yield from _walk(c)

        for i, it in enumerate(self.items):
            color = "#fdeee2" if i == self.sel else CARD
            for w in _walk(it["row"]):
                try:
                    w.configure(bg=color)
                except tk.TclError:
                    pass

    def _hover(self, row, on) -> None:
        """悬停高亮：仅作用于未选中的卡片，离开即还原，不与选中态冲突。"""
        idx = self._index_of(row)
        if idx < 0 or idx == self.sel:
            return
        color = "#fbf3ec" if on else CARD

        def _walk(w):
            yield w
            for c in w.winfo_children():
                yield from _walk(c)

        for w in _walk(row):
            try:
                w.configure(bg=color)
            except tk.TclError:
                pass

    def remove_at(self, idx):
        if idx < 0 or idx >= len(self.items):
            return
        it = self.items.pop(idx)
        it["row"].destroy()
        if self.sel == idx:
            self.sel = -1
        elif self.sel > idx:
            self.sel -= 1
        self._refresh_empty()

    def clear(self):
        for it in self.items:
            it["row"].destroy()
        self.items.clear()
        self.sel = -1
        self._refresh_empty()


class App:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.pending: list[str] = []
        self.done: list[str] = []
        self.queue: queue.Queue = queue.Queue()
        self.busy = False
        self.stop_flag = False
        self.started_at = 0.0
        self.cur_index = 0
        self.cur_total = 0
        self.cur_stage = 0.0
        self.conf = _load_conf()
        # Only options the user EXPLICITLY changed may override the auto-mode
        # classifier preset.  Controls save to conf only from their change
        # callbacks, so a key present in conf means "the user touched this" --
        # this also makes restored settings survive a restart.
        _conf_fields = {
            "engine": ("mode",), "profile": ("profile",),
            "edge": ("edge_smooth",),
            "hd": ("faithful_hd", "hd_scale", "hd"),
            "self_line": ("self_line",), "print_mm": ("print_mm",),
            "line_mm": ("line_mm",), "geom_colors": ("geom_colors",),
        }
        # 审计 F-17: GUI 固定全自动，start() 恒传 explicit=()；touched 仅由
        # 配置回调维护，当前不参与转换。保留字段以免破坏回调契约。
        # v8.7.0: 底部数据条的缓存——每张成品算一次，选中时直接显示，不重复栅格化
        self.quality_cache: dict[str, dict] = {}
        self.touched: set[str] = set()
        for _k, _fields in _conf_fields.items():
            if _k in self.conf:
                self.touched.update(_fields)

        root.title(APP_TITLE)
        _set_window_icon(root)
        root.configure(bg=BG)
        root.minsize(1120, 800)
        self._build_menu()   # v7.24.2: 顶部菜单栏（关于 / 版本信息）

        self._style()
        self._build()
        self._place()
        self._hook_dnd()
        self.root.bind("<Delete>", lambda _e: self.remove_selected())
        self._poll()

    # ------------------------------------------------------------- menu / about
    def _build_menu(self) -> None:
        """v7.24.2：顶部菜单栏，只放「关于」——版本信息与更新记录。"""
        try:
            import version_info as _vi
            self._vi = _vi
        except Exception:
            self._vi = None
        bar = tk.Menu(self.root)
        try:
            self.root.configure(menu=bar)
        except tk.TclError:
            return
        about = tk.Menu(bar, tearoff=0)
        bar.add_cascade(label="关于", menu=about)
        about.add_command(label="版本信息与更新记录", command=self._show_about)
        about.add_separator()
        about.add_command(label="参数说明书（通俗版）", command=self._open_param_doc)

    def _show_about(self) -> None:
        """弹出版本信息窗口：当前状态 + 完整迭代历史（可按类别筛选）。"""
        import version_info as _vi
        win = tk.Toplevel(self.root)
        win.title("关于 · 版本信息与更新记录")
        win.configure(bg=BG)
        win.resizable(True, True)
        win.transient(self.root)
        # 头部
        head = tk.Frame(win, bg=ACCENT)
        head.pack(fill="x")
        tk.Label(head, text="图片转 SVG  " + core.APP_VERSION,
                 bg=ACCENT, fg="#ffffff",
                 font=("Microsoft YaHei UI", 15, "bold")).pack(anchor="w", padx=16, pady=(12, 2))
        tk.Label(head, text=getattr(_vi, "CURRENT_TAGLINE", ""), bg=ACCENT,
                 fg="#fff4ea", font=FONT).pack(anchor="w", padx=16, pady=(0, 12))
        # 当前状态/进度（固定几行，不参与筛选）
        status = tk.Frame(win, bg="#fffaf5")
        status.pack(fill="x", padx=14, pady=(12, 4))
        for title, val in _vi.PROGRESS_NOTES:
            tk.Label(status, text="【%s】%s" % (title, val), bg="#fffaf5",
                     fg=TEXT, font=FONT_S, anchor="w", justify="left",
                     wraplength=680).pack(fill="x", pady=1)
        # 筛选按钮：全部 / 引擎 / 模型 / 算法 / 修复 / 界面 / 提速 / 打包 / 基线
        filtbar = tk.Frame(win, bg=BG)
        filtbar.pack(fill="x", padx=14, pady=(8, 2))
        sel = tk.StringVar(value="全部")
        counts = _vi.counts()
        order = ["全部", "引擎", "模型", "算法", "修复", "界面", "提速", "打包", "基线"]

        def render():
            txt.configure(state="normal")
            txt.delete("1.0", "end")
            cat = sel.get()
            rows = _vi.filtered(cat)
            txt.insert("end", "—— 版本迭代记录（%s · 共 %d 条，最新在上） ——\n\n"
                       % (cat, len(rows)))
            for ver, date, kind, desc in rows:
                disp, color = _vi.CATEGORIES.get(kind, (kind, TEXT))
                txt.insert("end", "%s  %s  " % (ver, date), ("ver",))
                txt.insert("end", "[%s] " % disp, ("cat_%s" % kind,))
                txt.insert("end", "%s\n\n" % desc)
                txt.insert("end", "")
            txt.configure(state="disabled")
            txt.yview_moveto(0)

        btns = []
        for name in order:
            if name != "全部" and not counts.get(name):
                continue  # 没有该类就不出按钮
            label = "%s(%d)" % (name, counts.get(name, 0))
            b = tk.Radiobutton(filtbar, text=label, variable=sel, value=name,
                               command=render, indicatoron=0, bg=BG,
                               selectcolor="#fdeee2", relief="groove",
                               font=FONT_S, padx=6, pady=2)
            b.pack(side="left", padx=(0, 3), pady=2)
            btns.append(b)
        # 正文（可滚动、只读）
        body = tk.Frame(win, bg="#fffaf5")
        body.pack(fill="both", expand=True, padx=14, pady=(4, 8))
        txt = tk.Text(body, wrap="word", bg="#fffaf5", fg=TEXT,
                      font=FONT, relief="flat", highlightthickness=0,
                      padx=10, pady=6)
        for kind, (_, color) in _vi.CATEGORIES.items():
            txt.tag_configure("cat_%s" % kind, foreground=color,
                              font=("Microsoft YaHei UI", 9, "bold"))
        txt.tag_configure("ver", foreground=ACCENT_D,
                          font=("Microsoft YaHei UI", 9, "bold"))
        sb = ttk.Scrollbar(body, orient="vertical", command=txt.yview)
        txt.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        txt.pack(side="left", fill="both", expand=True)
        render()
        # 底部关闭
        bottom = tk.Frame(win, bg=BG)
        bottom.pack(fill="x", padx=14, pady=(0, 12))
        ttk.Button(bottom, text="关闭", command=win.destroy).pack(side="right")
        # 窗口大小与居中（调大以容纳更多历史）
        win.update_idletasks()
        w, h = 780, 640
        x = win.winfo_x() + max(0, (win.winfo_width() - w) // 2)
        y = win.winfo_y() + max(0, (win.winfo_height() - h) // 2)
        win.geometry("%dx%d+%d+%d" % (w, h, x, y))

    def _open_param_doc(self) -> None:
        """打开通俗版参数说明书（v8.7 起随 exe 内置，交付目录另有一份）。"""
        import os
        import sys
        name = "参数说明书-通俗版.md"
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        cands = [
            # PyInstaller onefile 解压目录（datas 内置的那份）
            os.path.join(getattr(sys, "_MEIPASS", ""), name),
            # exe 同目录（用户手动放的版本号副本旁）
            os.path.join(exe_dir, name),
            # 源码运行时：img2svg 的上一层
            os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), name),
        ]
        for cand in cands:
            if cand and os.path.isfile(cand):
                try:
                    os.startfile(cand)
                    return
                except Exception:
                    pass
        messagebox.showinfo(
            APP_TITLE,
            "没找到参数说明书文件。\n\n"
            "它应该与 exe 放在同一个文件夹里，文件名：参数说明书-通俗版%s.md\n"
            "也可以到「关于 → 版本信息与更新记录」查看每次更新内容。"
            % core.APP_VERSION,
        )

    # ------------------------------------------------------------- styling
    def _style(self) -> None:
        st = ttk.Style(self.root)
        try:
            st.theme_use("clam")
        except tk.TclError:
            pass
        st.configure(".", background=BG, foreground=TEXT, font=FONT)
        st.configure("TLabel", background=CARD, foreground=TEXT, font=FONT)
        st.configure("Muted.TLabel", background=CARD, foreground=MUTED, font=FONT_S)
        st.configure("TButton", background="#f1eee9", foreground=TEXT, font=FONT,
                     borderwidth=0, focusthickness=0, padding=(10, 5))
        st.map("TButton", background=[("active", "#e6e1da")])
        st.configure("Accent.TButton", background=ACCENT, foreground="#ffffff",
                     font=("Microsoft YaHei UI", 10, "bold"), padding=(22, 9))
        st.map("Accent.TButton", background=[("active", ACCENT_D), ("disabled", "#e7b79c")])
        st.configure("Stop.TButton", background="#8d857c", foreground="#ffffff",
                     font=("Microsoft YaHei UI", 10, "bold"), padding=(16, 9))
        st.map("Stop.TButton", background=[("active", "#6f6862"), ("disabled", "#c9c3bb")])
        st.configure("Horizontal.TProgressbar", background=ACCENT, troughcolor="#ece7e0",
                     borderwidth=0, thickness=8)
        # 已完成区分隔条：橙色、加宽，提示用户可左右拖动调节预览/列表宽度
        try:
            st.configure("Sash", background=ACCENT, bordercolor=BORDER,
                         lightcolor=ACCENT, darkcolor=ACCENT, gripcount=0)
        except tk.TclError:
            pass

    def _card(self, parent, pad=12):
        outer = tk.Frame(parent, bg=BORDER)
        inner = tk.Frame(outer, bg=CARD)
        inner.pack(fill="both", expand=True, padx=1, pady=1)
        return outer, inner

    def _info_banner(self, parent, title, body) -> tk.Widget:
        """左侧橙色竖条的信息横幅：比纯白卡片更有层级感。"""
        outer = tk.Frame(parent, bg=ACCENT)
        inner = tk.Frame(outer, bg="#fffaf5")
        inner.pack(fill="both", expand=True, padx=3, pady=3)  # 3px 橙色外框
        bar = tk.Frame(inner, bg=ACCENT, width=4)
        bar.pack(side="left", fill="y")
        txt = tk.Frame(inner, bg="#fffaf5")
        txt.pack(side="left", fill="both", expand=True, padx=10, pady=8)
        tk.Label(txt, text=title, bg="#fffaf5", fg=ACCENT_D, font=FONT_B,
                 anchor="w").pack(fill="x")
        body_lbl = tk.Label(txt, text=body, bg="#fffaf5", fg=MUTED, font=FONT_S,
                            anchor="w", justify="left")
        body_lbl.pack(fill="x", pady=(3, 0))

        # 随面板宽度自适应换行（避免长说明被截断）
        def _wrap(e):
            body_lbl.configure(wraplength=max(120, e.width - 8))

        inner.bind("<Configure>", _wrap)
        return outer

    # --------------------------------------------------------------- layout
    def _build(self) -> None:
        root = self.root

        head = tk.Frame(root, bg=BG)
        head.pack(fill="x", padx=16, pady=(14, 8))
        # 橙色 logo 方块（替代默认 Tk 羽毛图标，强化品牌识别）
        logo = tk.Canvas(head, width=34, height=34, bg=BG, highlightthickness=0, bd=0)
        logo.create_rectangle(3, 3, 31, 31, fill=ACCENT, outline="", width=0)
        logo.create_text(17, 18, text="S", fill="#ffffff",
                         font=("Microsoft YaHei UI", 16, "bold"))
        logo.pack(side="left", padx=(0, 10))
        tk.Label(head, text=APP_TITLE, bg=BG, fg=TEXT, font=FONT_T).pack(side="left")
        # v7.24.2: 原来这里接了一行 APP_SUB（版本说明全文），随着每次发版越写越长，
        # 把标题栏撑爆。已移除，版本信息与更新记录改到顶部「关于」菜单里看。
        # 右侧：产品定位标识
        pill = tk.Label(head, text="● 全自动", bg="#fdeee2", fg=ACCENT_D, font=FONT_B,
                       padx=10, pady=4)
        pill.pack(side="right")
        # header 下方分隔线，区分标题区与内容区
        sep = tk.Frame(root, bg=BORDER, height=1)
        sep.pack(fill="x", padx=16, pady=(0, 6))

        oc, oc_in = self._card(root)
        oc.pack(fill="x", padx=16, pady=(0, 6))
        row = tk.Frame(oc_in, bg=CARD)
        row.pack(fill="x", padx=12, pady=8)
        tk.Label(row, text="输出目录", bg=CARD, fg=TEXT, font=FONT_B, width=7,
                 anchor="w").pack(side="left")
        self.outdir = tk.StringVar(value="")
        ttk.Entry(row, textvariable=self.outdir).pack(side="left", fill="x", expand=True, padx=(6, 6))
        ttk.Button(row, text="浏览…", command=self.pick_outdir).pack(side="left")
        ttk.Button(row, text="打开", command=self.open_outdir).pack(side="left", padx=(6, 0))
        # v7.20.0 全自动：平涂档位由程序按图片内容自己判断，界面只显示状态
        tk.Label(row, text="平涂", bg=CARD, fg=TEXT, font=FONT_B).pack(side="left", padx=(10, 0))
        tk.Label(row, text="自动识别", bg="#eaf5ec", fg="#256b34",
                 font=FONT_B, padx=8, pady=2).pack(side="left", padx=(6, 0))
        tip = tk.Frame(oc_in, bg=CARD)
        tip.pack(fill="x", padx=12, pady=(0, 8))
        tk.Label(tip, text="提示", bg="#fdf3ec", fg=ACCENT_D, font=FONT_S,
                 padx=6).pack(side="left")
        tk.Label(tip, text="不选择目录时，自动保存到所添加图片的同一个文件夹",
                 bg=CARD, fg=MUTED, font=FONT_S).pack(side="left", padx=(6, 0))

        # 可拖动分隔条：左右两栏宽度可手动调节（Sash 已在 _style 配成橙色）。
        lists = ttk.PanedWindow(root, orient="horizontal")
        lists.pack(fill="both", expand=True, padx=16, pady=(0, 6))

        pc, pc_in = self._card(lists)
        # 注意：本程序打包所用的 ttk/tcl 版本里，panedwindow 的 add 子命令不接受
        # -minsize（连 pane/paneconfigure 也不支持该选项）。往 add 传 minsize 会在
        # 启动时抛 TclError 导致程序打不开。这里只用 weight 让两栏可拖动即可。
        lists.add(pc, weight=1)
        pbar = tk.Frame(pc_in, bg=CARD)
        pbar.pack(fill="x", padx=10, pady=(8, 4))
        self.pending_lbl = tk.Label(pbar, text="待转换（0）", bg=CARD, fg=TEXT, font=FONT_B, anchor="w")
        self.pending_lbl.pack(side="left")
        ttk.Button(pbar, text="移除选中", command=self.remove_selected).pack(side="right")
        ttk.Button(pbar, text="添加", command=self.add_files).pack(side="right", padx=(0, 6))
        self.pending_gal = _Gallery(pc_in, self, "pending", self._on_pending_select,
                                    empty_text="把图片拖到这里\n或点击「添加」\n（每次只转 1 张）")
        tk.Label(pc_in, text="大图缩略 · 文件名在下方 · 每次只转 1 张（防止卡死）",
                 bg=CARD, fg=MUTED, font=FONT_S,
                 anchor="w").pack(side="bottom", fill="x", padx=10, pady=(0, 6))

        dcc, dcc_in = self._card(lists)
        lists.add(dcc, weight=1)
        dbar = tk.Frame(dcc_in, bg=CARD)
        dbar.pack(fill="x", padx=10, pady=(8, 4))
        self.done_lbl = tk.Label(dbar, text="已完成（0）", bg=CARD, fg=TEXT, font=FONT_B, anchor="w")
        self.done_lbl.pack(side="left")
        self.done_hint = tk.Label(dbar, text="↓ 最下方为最新转换", bg=CARD, fg=ACCENT_D,
                                  font=FONT_S, anchor="e")
        self.done_hint.pack(side="right")
        ttk.Button(dbar, text="打开所在目录", command=self.open_done_dir).pack(side="right", padx=(0, 6))
        ttk.Button(dbar, text="打开文件", command=self.open_done_file).pack(side="right", padx=(0, 6))

        # 已完成区：单列缩略图列表。右侧大图预览已于 v7.5.6 彻底移除
        # （曾在主线程同步栅格化近 10MB SVG 导致「未响应」），不再创建孤儿控件。
        done_body = tk.Frame(dcc_in, bg=CARD)
        done_body.pack(fill="both", expand=True, padx=10, pady=(0, 6))
        self.done_gal = _Gallery(done_body, self, "done", self._on_done_select,
                                 on_context=self._done_context, on_dbl=self._on_done_dbl)

        tk.Label(dcc_in, text="右键可复制文件 / 路径 · 双击打开", bg=CARD, fg=MUTED,
                 font=FONT_S, anchor="w").pack(side="bottom", fill="x", padx=10, pady=(0, 6))

        # 全自动模式说明：左侧橙色竖条的信息横幅（替代原来的纯白卡片，层级更清晰）
        self._info_banner(
            root,
            "● 全自动模式 · 自动识别图片类型与最佳参数，无需手动设置",
            "算法自动判断图片类型（动漫 / 照片 / 线稿 / 图标…），并自动决定色块数、干净度、边缘顺滑、高清化等参数；AI 超分使用显卡（GPU），之后的量化 / 描摹 / 曲线重拟合为 CPU 运算，大图需数分钟。",
        ).pack(fill="x", padx=16, pady=(0, 6))

        # v8.7.0: 底部数据条（对齐对方工具的状态栏）——每项独立一块，转换完成自动填数
        mbar = tk.Frame(root, bg=BG)
        mbar.pack(fill="x", padx=16, pady=(0, 4))
        self.metric_chips: list[tk.Label] = []
        for _i, _t in enumerate(("原图 —", "SVG —", "矢量图元 —",
                                 "达原度 SSIM —", "PSNR —", "耗时 —")):
            _bg = "#e6f2e8" if _i == 3 else "#e8edf3"
            _fg = "#256b34" if _i == 3 else "#2b4a6b"
            _lab = tk.Label(mbar, text=_t, bg=_bg, fg=_fg, font=FONT_S, padx=8, pady=3)
            _lab.pack(side="left", padx=(0, 6))
            self.metric_chips.append(_lab)

        bar = tk.Frame(root, bg=BG)
        bar.pack(fill="x", padx=16, pady=(0, 12))
        self.status = tk.Label(bar, text="把图片拖进来，或点击添加", bg=BG, fg=MUTED,
                               font=FONT, anchor="w")
        self.status.pack(side="left", padx=(0, 14))
        self.btn_start = ttk.Button(bar, text="开始转换", style="Accent.TButton", command=self.start)
        self.btn_start.pack(side="right")
        self.btn_stop = ttk.Button(bar, text="停止", style="Stop.TButton", command=self.stop,
                                   state="disabled")
        self.btn_stop.pack(side="right", padx=(0, 8))
        self.elapsed = tk.Label(bar, text="", bg=BG, fg=MUTED, font=FONT_S, width=10, anchor="e")
        self.elapsed.pack(side="right", padx=(0, 10))
        self.pct = tk.Label(bar, text="0%", bg=BG, fg=MUTED, font=FONT_S, width=5, anchor="e")
        self.pct.pack(side="right", padx=(0, 6))
        self.progress = ttk.Progressbar(bar, mode="determinate", length=200, maximum=100)
        self.progress.pack(side="right", padx=(0, 8))

    def _mark(self, *names: str) -> None:
        """Record Settings fields the user explicitly changed."""
        self.touched.update(names)

    def _place(self) -> None:
        self.root.update_idletasks()
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        conf = self.conf
        w = _conf_int(conf, "w", 0, 320, 8000) or min(1320, int(sw * 0.94))
        h = (_conf_int(conf, "h", 0, 320, 8000)
             or min(self.root.winfo_reqheight() + 8, int(sh * 0.94)))
        w = max(1040, min(w, sw - 40))
        h = max(780, min(h, sh - 60))
        x = _conf_int(conf, "x", None, 0, sw - 100)
        y = _conf_int(conf, "y", None, 0, sh - 100)
        if x is None or y is None:
            x, y = max(0, (sw - w) // 2), max(0, (sh - h) // 3)
        self.root.geometry("%dx%d+%d+%d" % (w, int(h), int(x), int(y)))
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self._save_job = None
        self.root.bind("<Configure>", self._on_configure, add="+")

    def _on_configure(self, event) -> None:
        if event.widget is not self.root:
            return
        if getattr(self, "_save_job", None):
            try:
                self.root.after_cancel(self._save_job)
            except Exception:  # noqa: BLE001
                pass
        self._save_job = self.root.after(600, self._remember_geometry)

    def _remember_geometry(self) -> None:
        try:
            if not self.root.winfo_exists():
                return
            if self.root.state() == "normal":
                _save_conf(w=self.root.winfo_width(), h=self.root.winfo_height(),
                           x=self.root.winfo_x(), y=self.root.winfo_y())
        except Exception:  # noqa: BLE001
            pass

    def _on_close(self) -> None:
        try:
            if getattr(self, "_save_job", None):
                self.root.after_cancel(self._save_job)
        except Exception:  # noqa: BLE001
            pass
        self._remember_geometry()
        try:
            self.root.destroy()
        except Exception:  # noqa: BLE001
            pass

    # ----------------------------------------------------------------- dnd
    def _hook_dnd(self) -> None:
        self.root.update_idletasks()
        try:
            self._drop = dnd.DropTarget(self.root, self._on_drop_paths, log=_log)
            if self._drop.ok:
                if _is_admin():
                    # UIPI: Explorer runs unelevated, so it cannot drop onto an
                    # elevated window - this is a Windows rule, not a bug here.
                    self.status.configure(
                        text="管理员模式下系统禁止拖放，请用「添加」或普通权限运行")
                    _log("dnd: hooked but running elevated -> drops blocked by UIPI")
                else:
                    self.status.configure(text="拖拽已就绪")
                    _log("dnd: native hook ok")
            else:
                self.status.configure(text="拖拽不可用，请点「添加」")
                _log("dnd: native hook failed")
        except Exception as exc:  # noqa: BLE001
            _log("dnd: exception %r" % exc)
            self.status.configure(text="拖拽不可用，请点「添加」")

    def _on_drop_paths(self, paths) -> None:
        # called from inside the window procedure: never touch Tk here,
        # just hand the paths to the main loop (Tcl re-entrancy would crash)
        try:
            self.queue.put(("drop", list(paths)))
        except Exception:  # noqa: BLE001
            pass

    # ---------------------------------------------------------------- files
    def add_files(self) -> None:
        paths = filedialog.askopenfilenames(
            title="选择图片",
            filetypes=[("图片", " ".join("*" + e for e in sorted(core.SUPPORTED_EXT))),
                       ("所有文件", "*.*")])
        self._add(list(paths))

    def _add(self, paths) -> None:
        # 审计 F-04: 后台线程持有 jobs 快照，转换中改动 pending 会让列表与
        # 实际产出脱节（删掉的图仍被转换、新拖入的图不进本轮）。
        if self.busy:
            self.status.configure(text="正在转换，请等本张完成或先点「停止」")
            return
        # v7.5.2: 硬性单张。一次拖入多张时只取第一张有效的；列表里已有图时
        # 先清掉再放新的（避免越堆越多、连续转换把主线程和内存拖垮）。
        paths = list(paths)
        chosen = None
        rejected = []  # 不被支持的类型（如 .gif），用于提示
        for p in paths:
            p = str(p).strip().strip('"')
            if not os.path.isfile(p):
                continue
            ext = os.path.splitext(p)[1].lower()
            # v7.5.7: 对外不接受 GIF 等不支持格式——直接拦截，不放入待转换区
            if ext == ".svg" or ext not in core.SUPPORTED_EXT:
                rejected.append(p)
                continue
            if p in self.pending or p in self.done:
                continue
            chosen = p
            break
        if chosen is None:
            if rejected:
                self.status.configure(
                    text="已忽略不支持的格式（如 GIF）；仅接受 %s"
                    % "/".join(sorted(core.SUPPORTED_EXT)))
            return
        if self.pending:
            self.pending_gal.clear()
            self.pending.clear()
        self.pending.append(chosen)
        thumb = self._make_thumb(
            chosen, is_svg=False, size=(THUMB_PENDING, THUMB_PENDING_H))
        self.pending_gal.add(chosen, thumb, os.path.basename(chosen),
                             self._img_sub(chosen))
        self.pending_lbl.configure(text="待转换（%d）" % len(self.pending))
        n = len(paths)
        if n > 1:
            self.status.configure(
                text="每次只转 1 张 · 已取第 1 张（忽略其余 %d 张）" % (n - 1))
        else:
            self.status.configure(text="已添加 1 张 · 每次只转 1 张")

    def remove_selected(self) -> None:
        if self.busy:
            self.status.configure(text="正在转换，暂不能移除")
            return
        idx = self.pending_gal.sel
        if idx < 0 or idx >= len(self.pending):
            return
        self.pending_gal.remove_at(idx)
        del self.pending[idx]
        self.pending_lbl.configure(text="待转换（%d）" % len(self.pending))
        self.status.configure(text="已移除 1 张")

    def pick_outdir(self) -> None:
        d = filedialog.askdirectory(title="选择输出目录")
        if d:
            self.outdir.set(d)

    def open_outdir(self) -> None:
        d = self.outdir.get().strip()
        if not d and self.done:
            d = os.path.dirname(self.done[0])
        if d and os.path.isdir(d):
            try:
                os.startfile(d)  # type: ignore[attr-defined]
            except Exception as exc:  # noqa: BLE001
                messagebox.showerror(APP_TITLE, "无法打开：%s" % exc)
        else:
            messagebox.showinfo(APP_TITLE, "请先选择输出目录。")

    def open_done_file(self) -> None:
        idx = self.done_gal.sel
        if idx < 0 or idx >= len(self.done):
            return
        p = self.done[idx]
        try:
            os.startfile(p)  # type: ignore[attr-defined]
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror(APP_TITLE, "无法打开：%s" % exc)

    def open_done_dir(self) -> None:
        if not self.done:
            return
        idx = self.done_gal.sel if 0 <= self.done_gal.sel < len(self.done) else len(self.done) - 1
        try:
            os.startfile(os.path.dirname(self.done[idx]))  # type: ignore[attr-defined]
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror(APP_TITLE, "无法打开：%s" % exc)

    # ------------------------------------------------------- thumbnails / previews
    def _make_thumb(self, path: str, is_svg: bool, size=None):
        size = size or THUMB
        if isinstance(size, (tuple, list)):
            bw, bh = int(size[0]), int(size[1])
        else:
            bw = bh = int(size)
        try:
            # 缩略图一律用源位图；v7.5.6 起不再解析 SVG（resvg_py 已移除）。
            with Image.open(path) as _src_im:
                im = _src_im.convert("RGB")
            im = _cover_image(im, (bw, bh))
        except Exception:
            im = Image.new("RGB", (bw, bh), "#ece7e0")
        try:
            return ImageTk.PhotoImage(im)
        except Exception:
            return None

    def _img_sub(self, path: str) -> str:
        try:
            with Image.open(path) as im:
                w, h = im.size
            mb = os.path.getsize(path) / 1e6
            return "%d×%d · %.2f MB" % (w, h, mb)
        except Exception:
            return ""

    # ------------------------------------------------------------- selection / ctx
    def _on_pending_select(self, _idx: int) -> None:
        pass

    def _set_metric(self, m: dict, took: float | None = None) -> None:
        """把一张成品的数据填到底部六个小格里（全部来自缓存，不重新计算）。"""
        sec = took if took is not None else m.get("calc_seconds", 0)
        texts = (
            "原图 %s (%.2f MB)" % (m.get("orig") or "—", m.get("orig_mb", 0.0)),
            "SVG %.2f MB" % m.get("svg_mb", 0.0),
            "矢量图元 %s · 色 %s" % (
                "{:,}".format(m.get("paths", 0)), "{:,}".format(m.get("colors", 0))),
            "达原度 SSIM %s" % (
                "%.2f%%" % (m["ssim"] * 100) if m.get("ssim") is not None else "—"),
            "PSNR %s" % ("%.2f dB" % m["psnr"] if m.get("psnr") is not None else "—"),
            "耗时 %.2f s" % (sec or 0),
        )
        for lab, txt in zip(self.metric_chips, texts):
            lab.configure(text=txt)

    def _on_done_select(self, idx: int) -> None:
        # 单击给出明确反馈（右键复制 / 双击打开），不触发任何栅格化。
        if 0 <= idx < len(self.done):
            path = self.done[idx]
            self.status.configure(
                text="已选中：%s · 右键复制文件 / 路径 · 双击打开"
                     % os.path.basename(path))
            q = self.quality_cache.get(path)
            if q:
                self._set_metric(q)

    def _on_done_dbl(self, _idx: int) -> None:
        self.open_done_file()

    def _add_done_card(self, path, thumb, plain, sub, badge="") -> None:
        """Append a completed-SVG card at the bottom and mark it 最新."""
        if getattr(self, "_done_newest", None) is not None:
            prev = self.done_gal.items[self._done_newest]
            prev["title_lbl"].configure(text=prev["plain_title"])
        self.done_gal.add(path, thumb, "● 最新  " + plain, sub, badge=badge)
        idx = len(self.done_gal.items) - 1
        self.done_gal.items[idx]["plain_title"] = plain
        self._done_newest = idx

    def _done_context(self, event, idx: int) -> None:
        if 0 <= idx < len(self.done):
            self.done_gal._select(idx)
            m = tk.Menu(self.root, tearoff=0)
            m.add_command(label="打印体检报告", command=lambda: self._show_printcheck(self.done[idx]))
            m.add_separator()
            m.add_command(label="复制文件", command=lambda: self._copy_file(self.done[idx]))
            m.add_command(label="复制路径", command=lambda: self._copy_path(self.done[idx]))
            m.add_separator()
            m.add_command(label="打开", command=self.open_done_file)
            m.add_command(label="打开所在目录", command=self.open_done_dir)
            try:
                m.tk_popup(event.x_root, event.y_root)
            finally:
                m.grab_release()

    def _show_printcheck(self, path: str) -> None:
        """从 SVG 的 metadata 里读体检报告，弹窗显示（跟着文件走，重启也在）。"""
        import re as _re
        import html as _html
        text = ""
        try:
            with io.open(path, encoding="utf-8", errors="ignore") as fh:
                svg = fh.read(200000)  # metadata 在开头，读前 200KB 足够
            m = _re.search(r'<metadata id="printcheck"[^>]*>(.*?)</metadata>',
                           svg, _re.S)
            if m:
                text = _html.unescape(m.group(1))
        except Exception:
            text = ""
        if not text:
            messagebox.showinfo(APP_TITLE,
                                "这个文件没有打印体检信息。\n"
                                "只有先定线填色引擎（3D 打印版）转出的 SVG 才带体检报告。")
            return
        win = tk.Toplevel(self.root)
        win.title("打印体检报告 · " + os.path.basename(path))
        win.configure(bg=BG)
        win.transient(self.root)
        tk.Label(win, text="打印体检报告", bg=BG, fg=TEXT,
                 font=FONT_T).pack(anchor="w", padx=16, pady=(14, 4))
        body = tk.Frame(win, bg="#fffaf5")
        body.pack(fill="both", expand=True, padx=14, pady=(0, 8))
        txt = tk.Text(body, wrap="word", bg="#fffaf5", fg=TEXT, font=FONT,
                      relief="flat", highlightthickness=0, padx=12, pady=10)
        sb = ttk.Scrollbar(body, orient="vertical", command=txt.yview)
        txt.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        txt.pack(side="left", fill="both", expand=True)
        txt.insert("1.0", text)
        txt.configure(state="disabled")
        bottom = tk.Frame(win, bg=BG)
        bottom.pack(fill="x", padx=14, pady=(0, 12))
        ttk.Button(bottom, text="关闭", command=win.destroy).pack(side="right")
        win.update_idletasks()
        w, h = 560, 300
        x = win.winfo_x() + max(0, (win.winfo_width() - w) // 2)
        y = win.winfo_y() + max(0, (win.winfo_height() - h) // 2)
        win.geometry("%dx%d+%d+%d" % (w, h, x, y))

    def _flash_copied(self, msg: str) -> None:
        try:
            prev = self.status.cget("text")
            self.status.configure(text=msg + "  ✓")
            job = getattr(self, "_flash_job", None)
            if job:
                try:
                    self.root.after_cancel(job)
                except Exception:
                    pass
            self._flash_job = self.root.after(
                1500, lambda: self.status.configure(text=prev))
        except Exception:  # noqa: BLE001
            pass

    def _copy_path(self, path: str) -> None:
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(path)
            self.root.update()
            self._flash_copied("已复制路径")
        except Exception as exc:  # noqa: BLE001
            _log("copy_path failed: %r" % exc)

    def _copy_file(self, path: str) -> None:
        """Copy a *real file* (not its path) to the clipboard via CF_HDROP.

        Earlier builds called ``OpenClipboard`` etc. without setting ctypes
        argtypes/restype.  On 64-bit Windows that truncated the ``HGLOBAL`` pointer
        returned by ``GlobalLock`` to 32 bits, so ``memmove`` wrote to NULL and the
        call silently failed -- falling back to copying the *path string*, not the
        file.  Setting correct signatures makes the transfer actually work.
        """
        try:
            import ctypes
            from ctypes import wintypes

            k32 = ctypes.windll.kernel32
            u32 = ctypes.windll.user32
            for fn, argtypes, restype in (
                (k32.GlobalAlloc, [wintypes.UINT, ctypes.c_size_t], ctypes.c_void_p),
                (k32.GlobalLock, [ctypes.c_void_p], ctypes.c_void_p),
                (k32.GlobalUnlock, [ctypes.c_void_p], wintypes.BOOL),
                (k32.GlobalFree, [ctypes.c_void_p], ctypes.c_void_p),
                (u32.OpenClipboard, [ctypes.c_void_p], wintypes.BOOL),
                (u32.EmptyClipboard, [], wintypes.BOOL),
                (u32.SetClipboardData, [wintypes.UINT, ctypes.c_void_p], ctypes.c_void_p),
                (u32.CloseClipboard, [], wintypes.BOOL),
            ):
                fn.argtypes = argtypes
                fn.restype = restype

            CF_HDROP = 15
            GMEM_MOVEABLE = 0x0002
            GMEM_ZEROINIT = 0x0040

            class DROPFILES(ctypes.Structure):
                _fields_ = [("pFiles", wintypes.DWORD),
                            ("pt", wintypes.POINT),
                            ("fNC", wintypes.BOOL),
                            ("fWide", wintypes.BOOL)]

            data = (path + "\0\0").encode("utf-16-le")   # double NUL 终止列表
            df = DROPFILES()
            df.pFiles = ctypes.sizeof(DROPFILES)
            df.pt = (0, 0)
            df.fNC = 0
            df.fWide = 1
            buf = ctypes.string_at(ctypes.addressof(df),
                                   ctypes.sizeof(DROPFILES)) + data
            h = k32.GlobalAlloc(GMEM_MOVEABLE | GMEM_ZEROINIT, len(buf))
            if not h:
                raise ctypes.WinError()
            p = k32.GlobalLock(h)
            if not p:
                k32.GlobalFree(h)
                raise ctypes.WinError()
            ctypes.memmove(p, buf, len(buf))
            k32.GlobalUnlock(h)
            ok = False
            for _ in range(10):
                if u32.OpenClipboard(None):
                    u32.EmptyClipboard()
                    res = u32.SetClipboardData(CF_HDROP, h)
                    u32.CloseClipboard()
                    if res:
                        ok = True
                        break
                time.sleep(0.05)
            if ok:
                self._flash_copied("已复制文件，可直接粘贴发送")
                return
            k32.GlobalFree(h)   # 所有权未转移给剪贴板 -> 释放
        except Exception as exc:  # noqa: BLE001
            _log("copy_file CF_HDROP failed: %r" % exc)
        # 兜底：复制路径文本（用主窗口剪贴板，避免再建 Tk 实例）
        self._copy_path(path)

    def stop(self) -> None:
        if not self.busy:
            return
        self.stop_flag = True
        # v7.31.0：立刻置位事件，转换线程在下一个阶段边界就会抛 Cancelled。
        # 之前只在「每张图开始前」检查一次，一张图要跑几十秒，点了停止像没反应。
        if getattr(self, "cancel_event", None) is not None:
            self.cancel_event.set()
        self.status.configure(text="正在停止…")
        self.btn_stop.configure(state="disabled")

    def start(self) -> None:
        if self.busy:
            return
        if not self.pending:
            messagebox.showwarning(APP_TITLE, "请先添加要转换的图片。")
            return
        outdir = self.outdir.get().strip()
        jobs, bad = [], []
        for src in list(self.pending):
            d = outdir or os.path.dirname(src)
            try:
                os.makedirs(d, exist_ok=True)
            except OSError as exc:
                bad.append("%s → %s" % (os.path.basename(src), exc))
                continue
            dst = core.unique_dst(d, core.out_stem())
            jobs.append((src, dst))
        if bad:
            messagebox.showerror(APP_TITLE, "输出目录不可用：\n" + "\n".join(bad[:5]))
            if not jobs:
                return
        # 全自动：强制自动识别图片类型，所有描摹参数由算法决定，不读取任何手动控件
        settings = build_settings({
            "mode": core.MODE_AUTO,
            "flat": "auto",
            "explicit": ("flat_level",),
        })

        self.busy = True
        self.stop_flag = False
        # 每轮转换都用全新的事件，避免上一轮的置位残留
        self.cancel_event = threading.Event()
        settings.cancel = self.cancel_event
        self.started_at = time.time()
        self.cur_total = len(jobs)
        self.cur_index = 0
        self.cur_stage = 0.0
        self.btn_start.configure(state="disabled", text="转换中…")
        self.btn_stop.configure(state="normal")
        self.progress.configure(value=0)
        if len(jobs) > MAX_PENDING:        # 双保险：无论列表状态如何，永远只跑 1 张
            jobs = jobs[:MAX_PENDING]
            self.cur_total = len(jobs)
        self.status.configure(text="开始转换 %d 张（单张模式 · 自动识别）…" % len(jobs))
        _log("START %d jobs mode=auto(explicit=()) single=%s" % (len(jobs), MAX_PENDING))
        threading.Thread(target=self._run, args=(jobs, settings), daemon=True).start()

    def _stage(self, msg: str) -> None:
        """进度回调 = 取消检查点。

        各引擎的 step() 都只是 `if progress: progress(msg)`，不再自己做判断，
        所以把取消检查放在这里最有效：用户一点停止，下一个阶段边界就抛异常，
        异常沿调用链冒泡回 _run，立即结束。
        """
        if getattr(self, "cancel_event", None) is not None and self.cancel_event.is_set():
            raise core.ConversionCancelled()
        self.queue.put(("stage", msg))

    def _run(self, jobs, settings) -> None:
        for i, (src, dst) in enumerate(jobs, 1):
            if self.stop_flag:
                self.queue.put(("stopped", None))
                return
            self.queue.put(("index", (i, len(jobs), os.path.basename(src))))
            try:
                t0 = time.time()
                info = core.convert(src, dst, settings, progress=self._stage)
                # 统一命名：转完后按识别类型重命名（LumVec-<时间>-anime.svg）。
                # 失败也不影响已生成的文件，原 dst 会被原样保留。
                dst = core.rename_with_type(dst, info)
                info["dst"] = dst
                took = time.time() - t0
                # v8.7.0: 底部数据条。指标只用于展示，不参与转换；算失败也不影响成品。
                try:
                    import metrics as _mq
                    info["quality"] = _mq.measure(src, dst)
                except Exception as _qe:
                    _log("画质数据跳过: %s" % _qe)
                # v7.5.5 / I-02：后处理已下沉到 core.convert（GUI 与 CLI 共用）。
                # 这里只透传 info；"已自动修复瓦片 / 已修正打底色块" 徽标由
                # _poll 读取 info["tilefix"] / info["backdrop_fixed"] 渲染，
                # 不再重复执行，保证两条入口产物一致。
                self.queue.put(("done_one", (src, dst, info, took)))
            except core.ConversionCancelled:
                # 用户中途点了停止：不算失败，状态直接切到「已停止」
                self.queue.put(("stopped", None))
                return
            except Exception as exc:  # noqa: BLE001
                import traceback

                _log("FAIL %s\n%s" % (src, traceback.format_exc()))
                self.queue.put(("fail", (src, str(exc))))
        self.queue.put(("all_done", None))

    # ----------------------------------------------------------------- pump
    def _stage_progress(self, text: str) -> float:
        for word, frac in _STAGE_WORDS:
            if word in text:
                return frac
        return 0.0

    def _poll(self) -> None:
        """消费后台线程事件。

        v7.5.4 / 审计 F-01（高危）：旧实现只在 while 里捕 queue.Empty，任何
        一个 done_one 分支抛异常就会跳出整个 try，末尾 after(100, self._poll)
        永不执行 —— 轮询链死亡、busy 恒为 True、界面永久「转换中」，且
        windowed 打包下没有 stderr，连日志都不留。现在把「单事件处理」与
        「重挂轮询」彻底分离，finally 无条件重挂。
        """
        try:
            while True:
                try:
                    kind, payload = self.queue.get_nowait()
                except queue.Empty:
                    break
                try:
                    self._poll_event(kind, payload)
                except Exception:  # noqa: BLE001
                    _log("poll event %r failed\n%s" % (kind, traceback.format_exc()))
                    try:
                        self.status.configure(text="处理结果时出错，已跳过（详见日志）")
                    except Exception:
                        pass
            if self.busy:
                self.elapsed.configure(text="%.0f s" % (time.time() - self.started_at))
        finally:
            try:
                if self.root.winfo_exists():
                    self.root.after(100, self._poll)
            except Exception:
                pass

    def _poll_event(self, kind, payload) -> None:
        if kind == "drop":
            self._add(payload)
        elif kind == "index":
            i, n, name = payload
            self.cur_index, self.cur_total = i, n
            self.cur_stage = 0.0
            self.status.configure(text="[%d/%d] %s" % (i, n, name))
        elif kind == "stage":
            self.cur_stage = max(self.cur_stage, self._stage_progress(str(payload)))
            done = self.cur_index - 1 + self.cur_stage
            _v = 100.0 * done / max(1, self.cur_total)
            self.progress.configure(value=_v)
            self.pct.configure(text="%d%%" % int(_v))
            self.status.configure(text=str(payload))
        elif kind == "done_one":
            src, dst, info, took = payload
            if src in self.pending:
                idx = self.pending.index(src)
                self.pending_gal.remove_at(idx)
                self.pending.pop(idx)
            self.pending_lbl.configure(text="待转换（%d）" % len(self.pending))
            self.done.append(dst)
            tf = info.get("tilefix") or 0
            bf = info.get("backdrop_fixed") or 0
            badge = ""
            if tf:
                badge = "已自动修复瓦片 %d 处" % tf
            if bf:
                badge = (badge + " · " if badge else "") + "已修正打底色块 %d" % bf
            # v7.25.0 打印体检徽标：颜色数 + 一句话结论
            _pc = info.get("printcheck") or {}
            if _pc.get("level") and _pc.get("level") != "none":
                _mark = {"good": "✓", "ok": "·", "warn": "!"}.get(_pc["level"], "")
                _short = {"good": "很好打", "ok": "可以打", "warn": "细节多"}
                _pc_badge = "%s体检 %d 色 · %s" % (
                    _mark, _pc.get("colors", 0),
                    _short.get(_pc["level"], "已体检"))
                badge = (badge + " · " if badge else "") + _pc_badge
            # v7.5.1: 卡片缩略图改用源图，避免在主线程用 resvg 解析
            # 近 10 MB / 4 万 path 的成品 SVG（这是「未响应」的第二个来源）。
            thumb = self._make_thumb(src, is_svg=False)
            plain = os.path.basename(dst)
            sub = "%s  识别：%s · %d 路径 · %.1f MB · %.0fs" % (
                time.strftime("%H:%M:%S"), info.get("auto_label", ""),
                info.get("paths", 0), info.get("bytes", 0) / 1e6, took)
            self._add_done_card(dst, thumb, plain, sub, badge)
            # v8.7.0: 把这张的数据填进底部状态条并缓存（选中时可再看）
            _q = info.get("quality")
            if _q:
                self.quality_cache[dst] = _q
                self._set_metric(_q, took)
            # 后处理由 core.convert 统一完成，缩略图来自源图
            self.done_lbl.configure(text="已完成（%d）" % len(self.done))
            self.cur_stage = 1.0
            _v2 = 100.0 * self.cur_index / max(1, self.cur_total)
            self.progress.configure(value=_v2)
            self.pct.configure(text="%d%%" % int(_v2))
        elif kind == "fail":
            src, err = payload
            messagebox.showerror(APP_TITLE, "%s 转换失败：\n%s\n\n日志：%s"
                                 % (os.path.basename(src), err, LOG_PATH))
            if src in self.pending:
                idx = self.pending.index(src)
                self.pending_gal.remove_at(idx)
                self.pending.pop(idx)
            self.pending_lbl.configure(text="待转换（%d）" % len(self.pending))
        elif kind in ("all_done", "stopped"):
            self.busy = False
            self.btn_start.configure(state="normal", text="开始转换")
            self.btn_stop.configure(state="disabled")
            if kind == "all_done":
                self.progress.configure(value=100)
                self.pct.configure(text="100%")
            msg = ("全部完成，共 %d 张" % len(self.done)) if kind == "all_done" else "已停止"
            self.status.configure(text=msg)


def run_gui() -> int:
    _dpi_aware()
    root = tk.Tk()
    App(root)
    root.mainloop()
    return 0
