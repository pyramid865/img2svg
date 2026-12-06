# Lumina Studio 官方 Wiki 全量对照审查报告

> 审查对象：https://wiki.luminastudio.com.cn/zh/ 全部中文教程页
> 抓取时间：2026-11-08 · 覆盖 **136 篇 / 约 23.5 万字**（sitemap 全量，1 篇超时后已补抓）
> 本地对照：`F:\DSH-Work\workspace\img2svg\`、`HANDOFF.md`、`README.md`、`使用说明.md`、`lumina-svg-module\`
> 正文快照：`F:\DSH-Work\workspace\_dev\wiki_snapshot\`（单页 .txt + `GROUP_A_flow/B_convert/C_color/D_meta.txt` + `ALL.txt`）
> 抓取脚本：`F:\DSH-Work\workspace\_dev\fetch_wiki.py`

---

## 0. 结论先说

**是，需要重写，而且最该重写的不是代码，是三条写进文档和界面里的前提假设。**

| # | 我们一直这么认为 | 官方怎么说 | 判定 |
| --- | --- | --- | --- |
| 1 | 色块数 = 换料次数，打印要压到 ≤80 色 | 「这些数字描述的是不同层级，**不需要相等**」「**不是让你准备 48 卷料**」 | ❌ 明确否定 |
| 2 | 色差 ΔE 越小，打印越接近原图 | ΔE 是「模型预测色与目标色的差异，**不是对实体打印误差的保证**」 | ❌ 指标错位 |
| 3 | `qq3d-gap-filler` 描边补缝，导入 Lumina 会被剥离 | 136 页里 **零次** 出现该名称；官方要求「描边展开为填充路径」，且「描边宽度会真正进入 3MF」 | ❌ 依据来自旧项目 |
| 4 | 转 SVG 前先 4× 超分 + 256 色，越清楚越好 | 「原图像素越高，打印一定越清楚吗？**不一定**」「转成 SVG，不等于恢复细节」 | ⚠️ 方向需反转 |
| 5 | 我们按 `线宽/(尺寸/长边像素)` 算料珠像素 | 公式形式成立，但「**FDM 图片并不是真正由一颗颗方形像素拼出来的**」，且线宽不是常量、矢量模式不栅格化 | ⚠️ 适用范围要重写 |

**但要说清楚：工具本身没有作废。** 官方 FAQ 至今写着「SVG 模式，直接使用矢量图中的路径进行转换，**效果最好，但需要前期预处理 svg 图**」——我们做的正是这个「前期预处理」。要重写的是**理由、参数口径、SVG 契约和验收方式**，不是把整个工具删掉。

---

## 1. Wiki 全貌（136 篇）

| 板块 | 篇数 | 内容 |
| --- | --- | --- |
| `reference/` 参考手册 | 83 | converter-basic 15、preview-and-palette 10、lut-management 9、settings-import-export 9、model-features 8、color-matching 7、materials-and-recipes 7、vector-and-extraction 6、workspace-and-navigation 3、索引 9 |
| `knowledge/` 基础知识 | 24 | TD/HEX、色数/自由色/料槽、喷嘴等效分辨率、位图 vs 矢量、SVG 排错、色卡校准、层预览、大画幅 |
| `releases/` 版本月报 | 10 | 2026-03 → 2026-10 + 总览 + 1.x 版本史 |
| `project/` | 6 | FAQ、关于、许可、赞助、反馈、开发动态 |
| `tutorials/` | 5 | 梯度色卡生成打印 / 提取配置 / 切片 / 耗材映射 / 模型贴图 |
| `getting-started/` | 3 | 设备与切片软件配置、启动器激活、总览 |
| `legacy/` | 3 | 1.x 指南、2.x 指南、旧部署（空占位） |
| 顶层索引 | 2 | reference / tutorials |

**官方已经把「位图 → 分层色块 SVG」做成内置一级页面**「图像转矢量」：Mean Shift 平滑 → SLIC 超像素 → 边界细化 → Schneider 贝塞尔 + Potrace → 描边/覆盖修复，输出「封闭路径 + 有限调色板」的 SVG，点「发送到图像转换」后自动切**矢量模式**并带 Lumina 来源标记。
出处：[vectorizer-overview](https://wiki.luminastudio.com.cn/zh/docs/reference/vector-and-extraction/vectorizer-overview/) · [vectorizer-segmentation](https://wiki.luminastudio.com.cn/zh/docs/reference/vector-and-extraction/vectorizer-segmentation/) · [vectorizer-curve-and-filtering](https://wiki.luminastudio.com.cn/zh/docs/reference/vector-and-extraction/vectorizer-curve-and-filtering/)

---

## 2. 官方叠色的真实工作流（我们的工具只占第 4 步之前）

```
① 设置：切片软件 / 打印机 / 喷嘴 → 决定线宽、层高、3MF 里的机器元数据
② 校准：每种耗材打白底 + 黑底梯度卡（0.04/0.08/0.10 mm）→ 拍照提取 → 建立「耗材档案」
        或：打印 LUT 校准板 → 照片校色（ColorChecker）→ 提取「经典 LUT」
③ 图像转换：选颜色来源（默认耗材档案）→ 上传图片 → 选建模模式（高保真 / 像素艺术 / 矢量）
            → 成品宽高 mm → 量化颜色数（默认 48）→ 预览
④ 【我们在这里】外部把插画整理成干净 SVG，上传 → 走「矢量模式」
⑤ 颜色匹配：SVG 的显示色 → 落入当前 LUT/耗材档案的「可达色」→ 求解逐层耗材配方（5 层左右）
⑥ 验收：Lumina 2D/3D 预览 → 生成 3MF → 切片器逐层预览 → 小尺寸试打实物
⑦ 结构：底板厚度/填充率、单双面、外轮廓、浮雕、透明镀层、大画幅分片（由 Lumina 决定）
```

关键：**SVG 只描述图形路径和显示颜色，不知道你有哪些耗材，也没有完成打印配方**。
> 「因为 SVG 只描述图形路径和显示颜色，并不知道你手上有哪些耗材，也没有完成打印配方。选择 LUT 或耗材档案后，Lumina 才能把图像颜色映射到实际层叠方案。」
> — [bitmap-to-svg](https://wiki.luminastudio.com.cn/zh/docs/knowledge/bitmap-to-svg/)

官方的「层」= **Z 向的光学叠色层/耗材配方层**（第 1 层是观赏面），我们的「层」= SVG 里一个 2D 色块 `<path>`。**同名不同物**，这是所有误解的根源。

---

## 3. 逐条对照（含本地文件定位）

| 项 | 本地位置 | 我们的表述 | 官方证据 | 判定 |
| --- | --- | --- | --- | --- |
| A | `HANDOFF.md` §1.3 / §4.4-2 / §5.1；`core.py:573-577`；`gui.py:430`；`qq3d_like._cap_print_palette` | 「色块数量 = 换料次数」「≤80 减少换料次数」 | [color-count-free-color-object-slot](https://wiki.luminastudio.com.cn/zh/docs/knowledge/color-count-free-color-object-slot/)：「量化颜色数…**不代表真实线盘数、AMS 槽位数或 3MF 对象数**」「一张图片可以被量化成 48 个颜色组，再用 4 卷真实耗材和 5 层叠色配方表现」；[quantize-colors](https://wiki.luminastudio.com.cn/zh/docs/reference/converter-basic/quantize-colors/)：「**不是打印机耗材数量，也不是最终 3MF 里的对象数量**」 | ❌ 重写 |
| B | 同上；`使用说明.md:24` | 色数默认 160 / 256 | 官方量化颜色数**默认 48**，8–256 步长 8，解锁后上限 8192；且「**原生 SVG 矢量：形状直接按 SVG 填充和描边处理，不执行全图 K-Means**」 | ❌ 口径不对 |
| C | `README.md:35-39`；`lum.py:88-92`；`geom_trace.py:427-432`；`qq3d_like.py:235-239` | gap-filler 描边让相邻色块重叠填满接缝；「Lumina slicer deletes every path carrying qq3d-gap-filler」 | [svg-troubleshooting](https://wiki.luminastudio.com.cn/zh/docs/knowledge/svg-troubleshooting/)：「描边效果已经**在设计软件中展开为填充路径**」「只有描边、没有填充的线条，先执行描边转路径」「**盲目整体加粗可能堵住孔洞和小字**」；[vectorizer-output-enhancement](https://wiki.luminastudio.com.cn/zh/docs/reference/vector-and-extraction/vectorizer-output-enhancement/)：官方等价机制是生成 SVG 时的「启用描边（默认 0.5，0–20）+ 覆盖修复（最小覆盖率 0.998）」；[2026-05 月报](https://wiki.luminastudio.com.cn/zh/docs/releases/2026-05/)：「**描边宽度会真正进入 3MF**」 | ❌ 依据只来自 Lumina-Vec 0.9.2，2.0 未验证 |
| D | `print_mode.py` 全文件；`HANDOFF.md` §6.2 料珠宽度 | `bead_px = line_mm / (print_mm / 长边像素)`，按像素膨胀/合并窄带 | [nozzle-equivalent-resolution](https://wiki.luminastudio.com.cn/zh/docs/knowledge/nozzle-equivalent-resolution/)：公式 `等效像素 ≈ 尺寸 ÷ 实际线宽`、`PPI ≈ 25.4 ÷ 线宽`（形式等价），但「**路径可以形成连续曲线，所以 FDM 图片并不是真正由一颗颗方形像素拼出来的**」；线宽不常量（0.42 / 0.22、Arachne、外墙/首层各异）；[svg-raster-density](https://wiki.luminastudio.com.cn/zh/docs/reference/settings-import-export/svg-raster-density/)：SVG 只有「高保真」才按默认 **10.0 px/mm** 栅格化，「**原生矢量模式直接处理 SVG 几何，不读取该数值**」 | ⚠️ 公式可留，建模前提要重写 |
| E | `HANDOFF.md` §1.2 / §6.1；`_dev/validate.py` | CIELAB ΔE 是核心画质指标，与「嘻嘻宝」比 4.5–8 vs 1.5–3.9 | 官方 ΔE00 只用于：ColorChecker 校色结果、LUT 比较、梯度卡拟合、可达色候选排序、渐变分组；[material-achievable-colors](https://wiki.luminastudio.com.cn/zh/docs/reference/preview-and-palette/material-achievable-colors/)：「**ΔE 是模型预测色与目标色的差异，不是对实体打印误差的保证**」；[hue-protection](https://wiki.luminastudio.com.cn/zh/docs/reference/color-matching/hue-protection/)：色相正确但明暗变化「**正常**」 | ❌ 降级为辅助指标 |
| F | `aihd.py` / `hd_faithful.py` / 默认 4× 超分 + 256 色 | 越清楚打印越接近原图 | [bitmap-to-svg](https://wiki.luminastudio.com.cn/zh/docs/knowledge/bitmap-to-svg/)：「照片、毛发、皮肤、云雾和复杂材质纹理」「大量柔和阴影、半透明、发光和连续渐变」**通常不应强行矢量化**；「转成 SVG 后是不是一定更清晰？**不是**」；[nozzle-equivalent-resolution](https://wiki.luminastudio.com.cn/zh/docs/knowledge/nozzle-equivalent-resolution/)：「超过物理采样能力的细节会在模型生成或切片时被合并，**原图中的噪点也可能一起被保留下来**」 | ⚠️ 默认值与目标需反转 |
| G | `HANDOFF.md` §6.4 术语表「层（layer）= 一个颜色对应的一个 `<path>`」 | 同名词 | [vectorizer-color-and-detail](https://wiki.luminastudio.com.cn/zh/docs/reference/vector-and-extraction/vectorizer-color-and-detail/)：「颜色数量…**不是 SVG 形状数量**」；[actions](https://wiki.luminastudio.com.cn/zh/docs/reference/converter-basic/actions/)：「查看分层…生成**每一光学层**的图片」 | ❌ 术语重写 |
| H | `使用说明.md` / `README.md` 全文 | 无任何色卡、LUT、耗材档案、切片验证说明 | [gradient-card-generate-print](https://wiki.luminastudio.com.cn/zh/docs/tutorials/gradient-card-generate-print/) 等 5 篇教程；[bitmap-to-svg](https://wiki.luminastudio.com.cn/zh/docs/knowledge/bitmap-to-svg/)：「自动矢量化只负责整理图形结构，**不负责替你完成耗材校准**」 | ❌ 缺失，必须补 |
| I | `lumina-svg-module/README.md`（Workshop SDK / pyodide 路线） | 把矢量化塞进 Lumina 模块 | 2.0 已有内置「图像转矢量」一级页面 + 原生 SVG 管线（2026-04 月报「统一原生矢量管线」） | ⚠️ 定位需重估 |
| J | `HANDOFF.md` §8 差距表 / §9.4 | 把 Lumina-Vec 0.9.2 的行为当 Lumina 规范 | 官方 Wiki 136 页**零次**出现 Lumina-Vec / qq3d-gap-filler / vtracer；2026-10 月报「移除旧 Docker 部署…不应继续照旧版 Docker 教程搭建当前版本」 | ⚠️ 需标注「旧世代参考」 |

> 口径细节：FAQ（[project/faq](https://wiki.luminastudio.com.cn/zh/docs/project/faq/)）写「平面的模式只有 **<50 次换料**，一般是跟颜色数量有关，颜色层是 5 层，每层固定几种颜色」。这是经验量级，**不是**「SVG 里 N 个颜色 = N 次换料」的一一对应；color-count 页明确否定后者。两处并不矛盾，但我们的「256 色 = 256 次换料」推论两头都不成立。

---

## 4. 重写清单

### P0 · 立刻改（概念与文档，不动算法）

1. **删掉/改写「色块数 = 换料次数」的所有表述**
   - `HANDOFF.md` §1.3、§4.4-2、§5.1 表格、§6.4；`core.py:573-577` 进度日志；`gui.py:430` 提示文字；`qq3d_like.py` 封顶函数注释；`使用说明.md:24`。
   - 新说法：「控制 SVG 的**几何碎片数量**，避免生成小于一个线宽的形状；真实换料由材料通道数、叠色层数与切片器料槽映射决定，与 SVG 色数无一一对应」。
   - **功能保留**：`_cap_print_palette` 降色数对打印仍有价值，理由换成「减少无法打印的小碎片/加快预览」，目标值改为**按成品尺寸与线宽自适应**，不要固定 80。

2. **统一 gap-filler 的口径，消除文档自相矛盾**
   - `README.md:35-39` 说它让色块重叠填缝（打印有效），`HANDOFF.md` §9.4 说它只是预览遮缝且列为禁止照抄——**两份文档现在打架**。
   - `lum.py:88-92` 注释改成：「此行为来自 Lumina-Vec 0.9.2 `pipeline.py::add_gap_fillers()` 自述，**Lumina Studio 2.0 官方 Wiki 未确认**」。
   - 输出默认改为**纯填充路径**；若要遮缝，按官方口径在生成 SVG 时给每个路径输出同色描边（默认 0.5，0–20）并在导出前**展开为填充路径**；提供开关，默认关闭。

3. **重写验收标准（`HANDOFF.md` §1.2 / §6.1、`_dev/validate.py`）**
   - ΔE 降级为「屏幕保真度」辅助指标，不再当唯一画质验收。
   - 新增三段验收：Lumina 2D/3D 预览 → 切片器逐层预览（细线/孔洞是否还在）→ 同条件小样实物。
   - 新增「颜色可达性」检查项：SVG 里的 HEX 只是屏幕目标色，必须能落进当前 LUT/耗材档案的可达集合。

4. **重写 `使用说明.md`，补上官方前置流程**
   - 增加「交给 Lumina 之前」一节：设备/喷嘴设置 → 白底黑底梯度卡 → 耗材档案或经典 LUT → 上传 SVG 走矢量模式 → 预览 → 3MF → 切片逐层 → 小样。
   - 明确「HEX 只是屏幕目标色」「TD 值 Lumina 目前不直接用于校准」「透明背景 ≠ 无底板」。

### P1 · 代码与参数（需要跑对比验证后再动）

5. **`print_mode.py` 重写为「几何可打印性检查」**
   - `line_mm` 参数化：默认 0.42，增加 0.22（0.2 喷嘴）与自定义；不再硬编码常量。
   - 增加输出：`成品长边 mm ÷ 线宽 = 等效采样数`（100 mm/0.42 ≈ 238；150 ≈ 357；200 ≈ 476），并把「超分倍率 / 色数」上限由它反推。
   - 原生矢量模式下**不做逐像素标签重分配**，改为：统计形状的内切宽度 < 1 线宽 → 警告或几何简化；按 [svg-troubleshooting](https://wiki.luminastudio.com.cn/zh/docs/knowledge/svg-troubleshooting/)「不要让它在目标尺寸下比喷嘴线宽还细」。
   - 保留现有的「真线条加粗 / 过渡带并入邻居」判别逻辑，这部分与官方「去掉无法打印的小碎片」方向一致。

6. **新增 SVG 合规导出选项（Lumina 契约）**
   - 正确 `viewBox`、封闭路径、纯色填充、`fill-rule`、文字转路径、描边展开、**无滤镜/蒙版/剪切/外部资源**、无大量重合小碎片。
   - 「每颜色一个 `<path>`」改为「**每形状一个路径，同色允许多路径**」；术语表同步。
   - 输出时可选附带「目标成品尺寸 + 线宽 + 建议等效采样数」的元信息（写进注释或侧车 txt，不污染 SVG 几何）。

7. **色数控件与命名对齐官方**
   - `gui.py` 的「色块数量」改称「目标色组预算 / 几何碎片上限」，默认从 256 下调（官方默认 48；我们不必照抄，但要说明「256 是屏幕保真档，不是打印档」）。
   - 「挤出线宽 mm」→「切片线宽 mm」，加 0.22 档；「打印尺寸 mm」→「成品长边 mm」。

8. **重新定位工具（需你拍板）**
   - 路线 A：继续做「比官方内置矢量化器更干净的第三方预处理器」——那就对齐上面的 SVG 契约，把 §9 的「几何化重绘」方向做下去（**官方口径其实支持这个方向**：大色块、少碎片、连续曲线、少噪点）。
   - 路线 B：退化为「Lumina 合规 SVG 清理/规整器」，把描摹交给官方内置模块，我们只做几何修复与降碎片。
   - `lumina-svg-module`（Workshop SDK / pyodide 内置矢量化）在 2.0 已有官方实现的背景下，建议**冻结**，不再投入。

### P2 · 资料与术语

9. `HANDOFF.md` §8 表格标题改为「与 Lumina-Vec 0.9.2（旧世代参考）的差距」，并加注「官方 2.0 已内置矢量化、耗材档案求解、颜色工作站，本表不代表当前官方能力」。
10. `HANDOFF.md` §9.4 / §9.8 所有「导入 Lumina 时会被剥离」类结论，标注「依据 Lumina-Vec 源码，非官方 Wiki」。
11. 把本报告与 wiki 快照路径写进 `HANDOFF.md` §7 交接提示，避免下次再从旧项目反推官方行为。

---

## 5. 不需要重写 / 仍然成立

- **「插画 → 干净色块 SVG」这条主线有效**：FAQ 明确「SVG 模式…效果最好，但需要前期预处理 svg 图」，官方未废弃。
- **几何化重绘 > 像素忠实**（`HANDOFF.md` §9.6 的方向）：官方多处印证——「形状数不是质量分数」「不要只追求颜色数越多或形状数越多」「JPG 压缩块可能变成大量小色块」「去掉无法打印的小碎片」。**§9 的结论是对的，只是理由当时找错了（不是云端，是物理采样上限）**。
- **边缘平滑、去噪、细线保护有价值**：官方矢量化器有等价参数（平滑度、薄线检测半径 2.5 px、最小区域 50 px²、最小轮廓 10 px²、最小孔洞 4 px²、最小覆盖率 0.998）。我们的 `edge_smooth` / `line_layer` 可继续，但应对齐这些量纲。
- **AI 高清化不是全盘无用**：官方说「高像素原图可以给软件提供更多信息」，只是「超过物理采样能力的细节会被合并」——应改成**按目标尺寸自适应倍率**，而不是默认 4× 拉满。
- **exe 直给、离线、中文界面、对比图验收**这些工程约束与官方流程无关，全部保留。

---

## 6. 官方数字速查（写文档/改参数时直接引用）

| 项 | 官方值 | 出处 |
| --- | --- | --- |
| 量化颜色数 | 默认 **48**；8–256 步长 8；解锁上限 8192；**矢量模式不做全图 K-Means** | quantize-colors / unlock-quantize-ceiling |
| 等效分辨率 | `PPI ≈ 25.4 ÷ 线宽`；0.4 喷嘴 0.42 mm ≈ **60 PPI**；0.2 喷嘴 0.22 mm ≈ **115 PPI** | nozzle-equivalent-resolution |
| 单边等效采样 | 60 mm→143 / 100 mm→238 / 150 mm→357 / 200 mm→476（0.42 线宽） | 同上 |
| SVG 高保真采样密度 | 默认 **10.0 px/mm**（2.0–50.0，步进 0.1）；**原生矢量模式不读** | svg-raster-density |
| 叠色层高 | 0.04 / 0.08 / 0.10 mm；梯度卡首次建议 0.08 mm | gradient-card-generate-print |
| 底板厚度 | 默认 1.20 mm；0.24–10.00 mm，步进 0.08 | backing-thickness |
| 成品尺寸 | 普通 10–400 mm；大画幅上限 9999 mm | output-dimensions |
| 官方矢量化默认 | Mean Shift 15/25、最大工作像素 300 万、SLIC 区域 20、边缘敏感 0.8、边界细化 6、AA 容差 10 LAB ΔE、曲线误差 0.8 px、简化 0.45、最小区域 50 px²、最大合并色差 200、最小轮廓 10 px²、最小孔洞 4 px²、描边 0.5、薄线半径 2.5 px、最小覆盖率 0.998 | vectorizer-* 六页 |
| 换料量级 | 平面模式 **<50 次**；颜色层约 5 层 | project/faq |

---

## 7. 证据边界

- 官方 Wiki 每页均带「AI 辅助编写说明」并声明「按当前版本进行基础核对…可能存在疏漏」；本报告的结论以**页面明文**为准，未做源码级反向验证。
- `qq3d-gap-filler` / `vtracer` / `Lumina-Vec` / `OKLab` 在 136 页中**均未出现**，因此本报告对它们的判断是「官方未说明」，**不是**「官方明确禁止」。我们本地那套行为仍可能与某个未公开版本兼容，但不能再当成官方规范写进文档。
- 官方 FAQ 与 color-count 页在「换料与颜色数量的关系」上措辞略有张力（FAQ 说「一般跟颜色数量有关」，color-count 说「不需要相等」）；两者共同否定的是**一一对应**，本报告只采用这一点。
- 未做打印实测。P1 里所有涉及画质/参数的改动，**按你定的规矩必须附 ≥3× 放大对比图**再验收。

---

## 8. 建议下一步

1. 先做 P0（纯文档与注释，零画质风险），我可以一次性改完 `HANDOFF.md` / `README.md` / `使用说明.md` / `gui.py` 提示文字 / `lum.py` 注释。
2. P1-5 先做一个**只读诊断**：给一张现有 SVG 算出「成品 100 mm / 0.42 mm 线宽」下有多少形状内切宽度低于一个线宽，用数据决定要不要动 `print_mode.py`。
3. 路线 A / B 需要你拍板后再动主引擎。
