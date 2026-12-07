"""Entry point: GUI by default, batch CLI with --cli, headless check with --selftest."""

from __future__ import annotations

import argparse
import os
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import core  # noqa: E402


def _cli_settings(a, explicit=()) -> "core.Settings":
    """Build Settings from parsed CLI args (also used by the GUI/CLI parity test)."""
    return core.Settings(
        mode=a.mode, colors=a.colors, grid_width=a.grid,
        profile=a.profile, edge_smooth=a.edge,
        detail=a.detail, smooth=a.smooth, gap=a.gap, band=a.band,
        detail_layer=not a.no_detail, optimize=not a.no_opt,
        polish=not a.no_polish,
        ultra_detail=bool(getattr(a, "ultra_detail", False)),
        silhouette=bool(getattr(a, "silhouette", False)),
        # 审计 B-21: --hd 0 现在真正关闭 QQ3D 保真超分（引擎看 faithful_hd）。
        hd=(a.hd is not None and a.hd > 0),
        hd_scale=(a.hd if (a.hd is not None and a.hd > 0)
                  else (1.0 if (a.hd is not None and a.hd <= 0) else a.hd_scale)),
        faithful_hd=(not a.no_hd) and not (a.hd is not None and a.hd <= 0),
        hd_strength=a.hd_strength,
        self_line=bool(a.self_line), ai_line=bool(a.ai_line), print_mm=float(a.print_mm or 0.0),
                      line_mm=float(a.line_mm or 0.42),
                      geom_colors=a.geom_colors, geom_tol=a.geom_tol,
                      geom_expand=a.geom_expand, geom_seam=a.geom_seam,
                      silk_colors=a.silk_colors, silk_chord=a.silk_chord,
                      silk_tol=a.silk_tol, silk_smooth=a.silk_smooth,
                      silk_rare=a.silk_rare, silk_fit=a.silk_fit,
                      silk_contrast_de=a.silk_contrast_de,
                      silk_contrast_area=a.silk_contrast_area,
                      silk_print_mm=a.silk_print_mm,
                      silk_print_scale=a.silk_print_scale,
                      silk_band_sigma=a.silk_band_sigma,
                      silky_strength=a.silky_strength,
                      flat_level=a.flat,
                      seamless=not a.tiled,
                      explicit=tuple(sorted(set(explicit))),
    ).normalised()


def _cli(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="图片转SVG", description="图片转 SVG 矢量描摹工具")
    p.add_argument("images", nargs="+", help="输入图片")
    p.add_argument("-o", "--outdir", default="", help="输出目录（默认与图片同目录）")
    p.add_argument("--mode", choices=["auto", "qq3d", "silk", "silkclean", "silkprint", "geom", "hybrid", "bands", "smooth", "fusion", "flatstyle", "silky", "xixi", "faceclean", "segregion", "linenet", "own", "ownlab", "lumina", "ai_line", "sketch", "potrace", "region", "ref", "print", "cel", "hifi", "flat", "wrap", "exact", "v8", "card", "v9"], default="auto",
                   help="auto=自动识别（推荐）, bands=平滑色带+阴影自然（v7.10 默认）, smooth=平滑大色块, qq3d=保真还原, silk=丝状顺滑(对标嘻嘻宝), silky=顺滑优先(合并小色块,牺牲细节), fusion=准色平涂(保真), flatstyle=平涂长弧, geom=几何化重绘, cel=色块, flat=印刷分色")
    p.add_argument("--flat", choices=["auto", "off", "light", "medium", "strong"], default="auto",
                   help="平涂浓度：auto=自动识别（默认，程序自己选档）/ off=原样170色 "
                        "/ light=轻 / medium=标准大色块 / strong=更平（细节少）")
    p.add_argument("--silky-strength", choices=["light", "medium", "strong"], default="medium",
                   help="silky 引擎归并强度: light=轻, medium=中(默认), strong=强(更顺滑但更丢细节)")
    p.add_argument("--colors", type=int, default=128,
                   help="cel: 色块数 16-32 / flat: 颜色数 16-256")
    p.add_argument("--profile", choices=["clean", "balanced", "detail"], default="clean",
                   help="qq3d 引擎色块干净度: clean=大块干净(默认), balanced=均衡, detail=精细保细节")
    p.add_argument("--edge", choices=["off", "soft", "normal", "strong"], default="normal",
                   help="边缘顺滑: normal=顺滑(默认), soft=轻度, strong=强, off=关闭")
    p.add_argument("--grid", type=int, default=1600, help="描摹网格宽度 px")
    p.add_argument("--detail", type=int, default=6, help="细节保留 0-20")
    p.add_argument("--smooth", type=int, default=2, help="平滑度 1-3")
    p.add_argument("--gap", action="store_true", help="分色模式补缝描边")
    p.add_argument("--band", action="store_true", help="渐变压平（去斑驳，可能损失小细节）")
    p.add_argument("--no-detail", action="store_true", help="关闭细节补回层")
    p.add_argument("--no-opt", action="store_true", help="不做体积压缩")
    p.add_argument("--no-polish", action="store_true",
                   help="关闭保画质后处理（相邻同色合并+少色图删碎块）。默认开启，可少 60%% 路径")
    p.add_argument("--ultra-detail", action="store_true",
                   help="超细节档（v8.9）：保住衣服云纹/浅色细条纹等所有细节；"
                        "代价是路径和文件大很多（约 12 万条/9MB）。仅 v9/auto 有效")
    p.add_argument("--silhouette", action="store_true",
                   help="补轮廓线（v9.3）：浅色手臂/腿贴纯白背景糊成一色时，"
                        "按非白度分割人物主体、把外轮廓细线补回 SVG。默认关，"
                        "只对这类图手动开")
    p.add_argument("--silhouette-only", action="store_true",
                   help="只补线不重转：images 依次给 [已有SVG, 原图]，"
                        "在该 SVG 上补回人物外轮廓线（原地修改并留 .bak）")
    p.add_argument("--hd", type=float, default=None, metavar="2|3|4",
                   help="旧引擎高清化倍率（2/3/4；0 或省略=不超分）。在 QQ3D 模式下 --hd 0 也会关闭 AI 保真超分")
    p.add_argument("--hd-scale", type=float, default=2.0,
                   help="qq3d 保真高清化倍率（默认 2×）")
    p.add_argument("--no-hd", action="store_true",
                   help="关闭保真高清化，直接用原图描摹")
    p.add_argument("--hd-strength", type=float, default=0.5,
                   help="高清化边界锐化强度 0-1")
    p.add_argument("--self-line", action="store_true",
                   help="启用自研形态学线条层（无需任何外部模型 / 权重）")
    p.add_argument("--ai-line", action="store_true",
                   help="叠加自研形态学线条层（无需 torch / 无需下载任何模型权重）")
    p.add_argument("--print-mm", type=float, default=0.0, metavar="MM",
                   help="打印长边尺寸（毫米），>0 时启用打印瘦身")
    p.add_argument("--line-mm", type=float, default=0.42, metavar="MM",
                   help="挤出线宽（毫米），默认 0.42")
    p.add_argument("--geom-colors", type=int, default=128, metavar="N",
                   help="geom 引擎目标色数（默认 128，建议 48-192）")
    p.add_argument("--geom-tol", type=float, default=2.0, metavar="PX",
                   help="geom 引擎曲线拟合容差 px（越大越平滑、段越少，默认 2.0）")
    p.add_argument("--geom-expand", type=float, default=1.0, metavar="PX",
                   help="geom 相邻色块外扩像素（>=tol 才无缝；默认 1.0）")
    p.add_argument("--geom-seam", type=float, default=0.8, metavar="PX",
                   help="geom 同色描边遮缝宽度 px（导入 Lumina 时剥离；0=关）")
    p.add_argument("--silk-colors", type=int, default=128, metavar="N",
                   help="silk 引擎量化色数（默认 128，嘻嘻宝中位 79-116）")
    p.add_argument("--silk-chord", type=float, default=4.5, metavar="PX",
                   help="silk 单条命令最大弦长 px（越小越密越贴，默认 4.5）")
    p.add_argument("--silk-tol", type=float, default=1.2, metavar="PX",
                   help="silk 弧/二次拟合容差 px（默认 1.2）")
    p.add_argument("--silk-smooth", type=float, default=0.8, metavar="S",
                   help="silk 标签投票平滑（默认 0.8）")
    p.add_argument("--silk-rare", type=float, default=0.001, metavar="F",
                   help="silk 稀有色合并阈值（去彩色碎斑；0=关，默认 0.001）")
    p.add_argument("--silk-fit", choices=["chord", "smooth"], default="chord",
                   help="silk 拟合层: chord=密集短段(推荐) / smooth=误差自适应(实验)")
    p.add_argument("--silk-contrast-de", type=float, default=0.0, metavar="DE",
                   help="silk 局部色差去斑 OKLab ΔE 门槛（0=关；推荐 0.10~0.16）")
    p.add_argument("--silk-contrast-area", type=float, default=8.0, metavar="PX",
                   help="silk 局部色差去斑面积上限 px（越小越保守，默认 8）")
    p.add_argument("--silk-print-mm", type=float, default=0.0, metavar="MM",
                   help="silk 打印可打印性：成品长边 mm（0=关；silkprint 档默认 263）")
    p.add_argument("--silk-print-scale", type=float, default=1.0, metavar="X",
                   help="silk 打印清碎区阈值倍率（1.0=恰好一个挤出点，默认）")
    p.add_argument("--silk-band-sigma", type=float, default=0.0, metavar="S",
                   help="silk 避线稿可变模糊上限 σ（0=关，实验）")
    p.add_argument("--tiled", action="store_true",
                   help="回退到分块多核并行（速度快 2-3 倍，但会出现瓦片拼接细线）")
    a = p.parse_args(argv)

    # v9.6.0 独立补线模式：不重新描摹，直接在已有 SVG 上补人物外轮廓。
    # 用法：程序 --cli --silhouette-only 已有的.svg 原图.png
    if getattr(a, "silhouette_only", False):
        import silhouette_edge as _se
        if len(a.images) < 2:
            print("补线模式需要两个参数：先给 SVG，再给原图。例：程序 --cli --silhouette-only a.svg b.png")
            return 3
        svg, src = a.images[0], a.images[1]
        if not os.path.isfile(svg) or not os.path.isfile(src):
            print("文件不存在:", svg, src)
            return 3
        r = _se.add_outline(svg, src, color="#9c7a66", width=2.0, backup=True)
        if r.get("ok"):
            print("补线完成: %s（%d 个点，原文件已备份 .bak）" % (svg, r["points"]))
            return 0
        print("补线失败:", r.get("reason", r))
        return 3

    # 审计 B-19: 数值参数越界时显式警告并钳位，不再静默被 core 内部钳位而让用户无感知。
    def _clamp(attr, lo, hi, cast=float):
        v = getattr(a, attr, None)
        if v is None:
            return
        try:
            fv = cast(v)
        except (TypeError, ValueError):
            return
        if fv < lo or fv > hi:
            clamped = max(lo, min(hi, fv))
            print("警告: --%s=%s 超出合理范围 [%s, %s]，已钳位为 %s"
                  % (attr, v, lo, hi, clamped))
            setattr(a, attr, clamped)
    _clamp("colors", 1, 768, int)
    _clamp("grid", 200, 4000, int)
    _clamp("detail", 0, 20, int)
    _clamp("smooth", 1, 3, int)
    _clamp("hd_scale", 0.5, 4.0)
    _clamp("hd_strength", 0.0, 1.0)
    _clamp("print_mm", 0.0, 2000.0)
    _clamp("line_mm", 0.05, 5.0)
    _clamp("geom_colors", 8, 512, int)
    _clamp("geom_tol", 0.2, 20.0)
    _clamp("geom_expand", 0.0, 20.0)
    _clamp("silk_colors", 8, 512, int)
    _clamp("silk_chord", 0.5, 20.0)
    _clamp("silk_tol", 0.1, 10.0)
    _clamp("silk_smooth", 0.0, 2.0)
    if a.hd is not None and (a.hd < 0 or a.hd > 4):
        a.hd = max(0, min(4, a.hd))
        print("警告: --hd 超出合理范围 [0, 4]，已钳位为 %d" % a.hd)
        a.hd = max(0.0, min(4.0, a.hd))

    # MODE_AUTO replaces Settings with a classifier preset.  Only options the
    # user EXPLICITLY gave on the command line may override that preset -- this
    # mirrors the GUI's "touched controls" semantics, so GUI and CLI agree.
    _given = {t.split("=", 1)[0] for t in argv if t.startswith("--")}
    _opt_field = {
        "--colors": "colors", "--profile": "profile", "--edge": "edge_smooth",
        "--grid": "grid_width", "--detail": "detail", "--smooth": "smooth",
        "--gap": "gap", "--band": "band", "--no-detail": "detail_layer",
        "--no-opt": "optimize", "--no-polish": "polish", "--ultra-detail": "ultra_detail",
        "--hd": "hd_scale",
        "--hd-scale": "hd_scale", "--hd-strength": "hd_strength",
        "--no-hd": "faithful_hd", "--self-line": "self_line", "--ai-line": "ai_line",
        "--print-mm": "print_mm", "--line-mm": "line_mm",
        "--geom-colors": "geom_colors", "--geom-tol": "geom_tol",
        "--geom-expand": "geom_expand", "--geom-seam": "geom_seam",
        "--silk-colors": "silk_colors", "--silk-chord": "silk_chord",
        "--silk-tol": "silk_tol", "--silk-smooth": "silk_smooth",
        "--silk-rare": "silk_rare", "--silk-fit": "silk_fit",
        "--silk-contrast-de": "silk_contrast_de",
        "--silk-contrast-area": "silk_contrast_area",
        "--silk-print-mm": "silk_print_mm",
        "--silk-print-scale": "silk_print_scale",
        "--silk-band-sigma": "silk_band_sigma",
        "--silky-strength": "silky_strength", "--flat": "flat_level",
        "--tiled": "seamless",
    }
    explicit = tuple(sorted({_opt_field[t] for t in _given if t in _opt_field}))

    s = _cli_settings(a, explicit)
    ok = fail = 0
    for src in a.images:
        if not os.path.isfile(src):
            print("跳过（不存在）:", src)
            fail += 1
            continue
        outdir = a.outdir or os.path.dirname(os.path.abspath(src))
        try:
            os.makedirs(outdir, exist_ok=True)
        except OSError as exc:
            # 审计 B-14: 旧版 makedirs 在 try 之外，目录不可写时整个 CLI 崩栈，
            # 连「总计」都不打印，退出码也丢失。
            print("失败:", src, "输出目录不可用:", exc)
            fail += 1
            continue
        dst = core.unique_dst(outdir, core.out_stem())
        try:
            info = core.convert(src, dst, s, progress=lambda m: print("   ", m, flush=True))
            # 统一命名：转完后按识别类型重命名（LumVec-<时间>-anime.svg）。
            dst = core.rename_with_type(dst, info)
            info["dst"] = dst
            if info.get("auto_label"):
                print("   识别为：%s（引擎 %s，置信度 %.0f%%）"
                      % (info["auto_label"], info["auto_engine"],
                         info.get("auto_confidence", 0) * 100))
            print("完成:", dst, info["paths"], "路径", round(info["bytes"] / 1e6, 2), "MB")
            # 打包后的 exe 里，引擎内部字段（如 linenet 的降级原因）平时看不到。
            # 排查「exe 与源码产出不一致」时用 IMG2SVG_DEBUG=1 一次性打出全部状态。
            if os.environ.get("IMG2SVG_DEBUG"):
                for _k in sorted(info):
                    print("    %-18s %s" % (_k, info[_k]))
            ok += 1
        except Exception as e:
            # 审计 B-16: 只给一行 str(e) 无法定位 core.convert 内部的静默降级。
            print("失败:", src, e)
            print(traceback.format_exc())
            fail += 1
    print("总计: 成功 %d, 失败 %d" % (ok, fail))
    # 审计 B-20: 0=全成功 / 2=部分失败 / 3=全部失败，脚本可据此决定是否重试。
    if fail == 0:
        return 0
    return 3 if ok == 0 else 2


def _selftest(argv: list[str]) -> int:
    """Headless smoke test used by the build script: writes selftest.log next to dst."""
    if len(argv) < 2:
        print("用法: --selftest <源图> <目标.svg>")
        return 2
    src, dst = argv[0], argv[1]
    log_path = os.path.join(os.path.dirname(os.path.abspath(dst)), "selftest.log")
    lines = []
    code = 0
    t0 = time.time()
    try:
        info = core.convert(src, dst, core.Settings(), progress=lambda m: lines.append("  " + m))
        lines.append("OK " + str(info))
    except Exception:
        code = 1
        lines.append("FAIL\n" + traceback.format_exc())
    lines.append("elapsed %.1fs" % (time.time() - t0))
    lines.append("frozen=%s meipass=%s" % (getattr(sys, "frozen", False),
                                            getattr(sys, "_MEIPASS", "-")))
    with open(log_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    return code


def _console_encoding() -> None:
    """Make Chinese log lines readable in a legacy (GBK) Windows console."""
    try:
        out = sys.stdout
        if out is None or not out.isatty():
            return
        import ctypes

        cp = ctypes.windll.kernel32.GetConsoleOutputCP()
        if cp:
            out.reconfigure(encoding="cp%d" % cp, errors="replace")
            sys.stderr.reconfigure(encoding="cp%d" % cp, errors="replace")
    except Exception:
        pass


def main() -> int:
    _console_encoding()
    argv = sys.argv[1:]
    # 审计 B-17: 允许子命令出现在任意位置（如 "a.jpg --cli"），否则会静默
    # 弹出 GUI，让用户误以为在跑批处理。
    for _flag in ("--selftest", "--cli"):
        if _flag in argv:
            _i = argv.index(_flag)
            _rest = argv[:_i] + argv[_i + 1:]
            return _selftest(_rest) if _flag == "--selftest" else _cli(_rest)
    if argv and argv[0] in ("-h", "--help"):
        print(__doc__)
        print("用法: 图片转SVG.exe                 # 打开图形界面")
        print("      图片转SVG.exe --cli a.jpg -o out --mode flat --colors 128")
        return 0
    from gui import run_gui

    return run_gui()


if __name__ == "__main__":
    # PyInstaller 单文件 exe 在 Windows 上走 spawn，子进程会重新解包并
    # 再次执行本模块；必须先 freeze_support() 才能安全使用 multiprocessing.Pool。
    import multiprocessing as _mp
    _mp.freeze_support()
    sys.exit(main())
