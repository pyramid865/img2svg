# 第三方组件与来源说明

本文件说明 `图片转 SVG` 使用的第三方组件、许可证，以及算法思想的来源，便于
分发时核对。本工具自身的代码除下列明确列出的组件外，均为本项目独立实现。

##  bundled / 运行时依赖（开源）

| 组件 | 用途 | 许可证 | 随 exe 分发 |
| --- | --- | --- | --- |
| [vtracer](https://github.com/visioncortex/vtracer) 0.6.15 | 默认栅格→矢量描摹 | MIT | 是 |
| [Real-ESRGAN](https://github.com/xinntao/Real-ESRGAN) `realesr-animevideov3`（`models/anime_sr.onnx`） | 洗色超分（双超分融合用） / 2× 超分 | BSD-3-Clause | 是 |
| [resvg](https://github.com/RazrFalcon/resvg)（`resvg_py.pyd`） | v7.6.1 起：渲染 SVG 做色板重映射（双超分融合） | MIT | 是 |
| numpy / Pillow / OpenCV / scipy / scikit-image / onnxruntime | 通用数值与图像库 | 各自 BSD / Apache-2.0 / MIT 等宽松许可 | 是 |

> **v7.5.6 起，运行时不再加载第三方检测 / 线条模型权重**；
> 默认线条层由本项目自研 `line_layer.py`（形态学黑帽 + ridge + 迟滞）实现。
>
> **v7.17.6 起新增 `linenet-v0.4.0.onnx`（自研轻量 U-Net，46.7 万参数，仅 CPU），
> v9.0.0 起新增 `student-line-v1.0.0.onnx` + `.data`（本项目自主训练的知识蒸馏学生模型，
> 24.3 万参数，老师为 MIT 授权的 Lumina-IMTVec v1.1.0 `line_net`，训练/导出细节见
> `交付/知识蒸馏训练包-v1.0.0/AI交接文档-知识蒸馏-v1.0.0.md`）。两者均为项目自有资产，
> 无外部模型授权限制；可用环境变量 `IMG2SVG_LINE_STUDENT=0` 回退到 `linenet-v0.4.0`。

> **v7.7.0 起 `potrace.exe` 不再随 exe 分发**：potrace 为 GPL-2.0（商用需另购许可），
> 按用户「无限制许可优先」的要求已从发布 spec 的 binaries 移除；实测 v7.7.0 exe 内
> 1351 个打包条目中零 potrace。`img2svg/potrace.exe` 仅保留在本地作实验对照，不进分发包。

##  已移除的依赖（历史问题，v7.5.3 起不再包含）

| 组件 | 问题 | 处理 |
| --- | --- | --- |
| `neroued_vectorizer` 0.2.0 | GPL-3.0-or-later。曾被 `lum.py` 作为可选引擎引用并被打进 exe；分发会触发对整个程序开源的要求 | **已完全移除**。该引擎改由本项目自研 potrace 管线（`ptr.py`：mean-shift + OKLab 量化 + potrace 曲线拟合）实现，功能保留、无 GPL 依赖 |
| Lumina-Vec `lumina_vec/lines.py`、`manga_net.py` | 来自第三方**私有**仓库，早期版本曾原样复制进 `_lv_lines/` 并打进 exe，且未附作者信息与致谢 | **已彻底删除整个目录**。「线条层」功能改由本项目自研 `line_layer.py`（多尺度黑帽 + ridge 检验 + 迟滞阈值 + potrace）实现；不依赖 torch、不下载任何模型权重、不含任何复制代码 |
| PiDiNet（`models/pidinet_table5.onnx` + `.data`） | 上游 LICENSE 首句：「It is just for research purpose, and commercial use should be contacted with authors first」——**仅授权研究用途**，不适合随对外分发的工具附带；旧说明含糊写成「以发布方许可为准」 | **v7.5.6 起完全移除**。`self_line` 功能位保留，改用项目自研 `line_layer.stroke_mask()` 形态学描线，无需任何模型 / 权重 |
| `vtracer10`（vtracer 1.0 + `simplify`） | 无任何 CLI / GUI 入口；A/B 实测同图 path 数 23414→106339、脸部出现细碎条纹，画质更差 | **v7.5.6 起移除**相关代码与打包项，默认描摹器固定为 vtracer 0.6 |
| `resvg_py`（v7.5.6–v7.6.0 期间） | 曾仅被已关闭的大图预览 / 缩略图分支使用，运行时从不调用 | **v7.5.6 起移除**；**v7.6.1 因双超分融合重新引入**（此时为运行时实际调用，MIT 许可，见上表） |
| `models/anime.pth`（Real-ESRGAN torch 权重） | 仅用于构建期导出 `anime_sr.onnx`，运行时从不加载 | **v7.5.6 起不再打包**，只保留 `.onnx` + `.data` |
| `Potrace`（`potrace.exe`，GPL-2.0） | 独立命令行描摹器，商用需另购许可；与用户「无限制许可优先」要求冲突 | **v7.7.0 起不再分发**。`MODE_PTRACE` 实验入口保留供本地对照，但发布 spec 已移除 binaries，exe 内零 potrace。高细节场景改由**自研混合引擎**（`hybrid_tracer.py`）承担 |

##  算法思想来源与致谢

本项目是 Lumina 叠色 3D 打印版画工作流中的**独立实现**。在方案设计阶段参考过
[Lumina-Vec](https://github.com/MESFET5198/Lumina-Vec) 公开的转换**思路**（分色带、
mean-shift 平滑、共享边界、线稿叠加、打印可打印性检查等），以及
`vtracer` / `Potrace` / `Real-ESRGAN` 的公开文档。这些属于算法思想与公开技术
方案，源码均为本项目独立编写，未复制该仓库代码。

代码注释中出现的 "Lumina-Vec" 字样仅用于说明思路来源与结果对标，不代表代码来源。

### 自研高细节描摹引擎（v7.7.0，MODE_HYBRID）

针对高细节插画（发丝 / 碎晶 / 强光）的碎线问题，v7.7.0 新增**完全自研**的
`hybrid_tracer.py`，无任何第三方源码、无模型权重、无外部许可依赖。其构成：

- `own_tracer.unify_ink_cc`：本项目自研的墨线统一（黑帽 + 连通域筛选），把被量化切碎的
  发丝 / 眼线连成连续顶层；
- `geom_trace` 长曲线基元拟合（L/A/Q/C，高精度坐标）：本项目自研的轮廓曲线拟合，
  替代短贝塞尔逐像素追阶梯；
- 大色块走角点切分 + 单段三次贝塞尔快速拟合（本项目自研）。

上述三项均为本项目作者独立编写，属算法思想层面的自主实现，**不涉及复制任何第三方代码**，
无需外部引用声明。（可对照的公开算法家族 vtracer 为 MIT，已在上表列出。）

### 自研平滑大色块引擎（v7.8.0 起，v7.9.0 增加阴影梯度护栏，MODE_SMOOTH）

针对高细节插画的「肤色色斑 + 发丝碎线」，v7.8.0 新增**完全自研**的 `smooth_tracer.py`，
同样零第三方源码、零模型、零外部许可依赖。其构成：

- OKLab 感知量化（`cel.flatten` / `cel.quantize`，项目自有）；
- **Sobel 局部梯度幅值**识别平滑区并统一主色（消除皮肤色阶斑块）——不依赖颜色判据、泛化好；
- `regionvec.merge_regions` 区域合并、`regionvec._arc_path` 做 L/A/Q 长弧拟合（均项目自有）。

设计依据来自对用户提供的 302 个参考 SVG（`V:\QQ\`）的逆向统计，属公开结果观察与算法思想层面，
**未复制任何参考工具的源码**。所用 numpy / OpenCV / Pillow 均为上表已有的宽松许可库。

### 自研色带引擎（v7.10.0，MODE_BANDS）

针对「柔和阴影被压成硬边大色块」，v7.10.0 新增**完全自研**的 `band_tracer.py`，
零第三方源码、零模型、零外部许可依赖。其构成：

- OKLab 频率平坦化采样 + k-means 量化（`cel.quantize`，项目自有）；
- 距边缘自适应模糊（`scipy.ndimage.distance_transform_edt` + OpenCV 归一化卷积）
  + 低对比区空间多数投票，使色带边界走平滑等值线；
- 碎块并入最近邻（高对比小点保留）、区域颜色取原图像素均值/中位数；
- `regionvec._arc_path` 做 L/A/Q 长弧拟合（项目自有）。

设计思想参考了对用户提供的 Lumina-Vec 0.9.2（MIT）源码的阅读，属算法思想层面，
**未复制其代码**；实现、参数与数据结构均为本项目独立编写。

**分发说明**：
- 早期 v7.5 / v7.5.1 / v7.5.2 的 exe 包含上述两类第三方代码（私有仓库复制 + GPL 依赖），**禁止分发**。
- v7.5.3 / v7.5.4 / v7.5.5 已清除上述两类，但仍附带 PiDiNet 权重（仅研究许可）；
  **若用于商业分发，请改用 v7.5.6 及以后版本**。
- 当前可分发版本：**v7.17.1（保真线）/ v7.18.1（舍弃细节线）**（运行时零外部检测模型、零复制代码、零 GPL 依赖；
  v7.18.1 新增的 `xixistyle.py` 为自研实现，风格参数来自对 312 个参考 SVG 的**统计测量**（色数/曲线占比/描边宽度），未复制任何第三方代码；
  MIT 许可的 resvg_py 用于融合渲染；完全自研的 `hybrid_tracer.py`、
  `smooth_tracer.py`（v7.9 阴影梯度护栏）与 `band_tracer.py`（v7.10 色带引擎）
  均为项目自有算法；GPL 的 potrace.exe 已不再随附，不影响合规）。
- v7.18.0 新增 `silky.py`（顺滑优先引擎）与 `smartmerge.py`（五官钉色 + 近色加权归并）：
  均为本项目独立自研，只调用本地已有的自研资产（color.py / flatfill.py / core.py）与
  通用数值库（numpy / scipy / skimage）。归并中的「共享边长÷(16+色距)」投票、钉黑钉白
  思路来自对网页版 clean 引擎算法思想的阅读学习（算法思想层面），**未复制其任何源码**。
- 外部引擎调研（Vecto 0.4.3 = MIT、vtracer 1.0 = MIT OR Apache-2.0）仅用于效果实测
  与算法思想参考，其源码/二进制均未进入本项目或分发包。
