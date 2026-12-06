# -*- coding: utf-8 -*-
"""先定线后填色引擎 (MODE_LINEFIRST)。

v7.22.0 起改用「色阶量化 + 空间投票」路线（借鉴开源项目 Lumina-IMTVec 的 bands 思路）。
旧的分水岭分区实现保留在文件末尾 `trace_watershed`，可用于回退对照。

为什么换路线（实测 5 张图，PSNR 平均 +3dB）：
  旧：先找"谷"当种子 → 分水岭长色块。渐变区的梯度在小数值间抖动，
      会被切成碎片；而平滑区又切得太粗，细节丢失。两头不讨好。
  新：先把整图量化成一套细密调色板（每像素归到最接近的一档），
      再对低对比区域「先按离边缘距离自适应模糊、再分配、再做高斯投票」，
      色阶边界因此被拉成平滑等值线；高对比区域（线、眼高光、眉）保持原始锐利分配。
      最后合并碎块、合并几乎同色的相邻档。
      量化本身就决定了分块，不依赖梯度抖动，渐变区不会被切碎，细节也能留住。

打印版输出（v7.26.0）：
  - 色块层：56 档量化色阶块（vtracer 平滑描摹），全部闭合实心
  - 补缝层：每个色块复制一份描边、颜色=它自己的颜色（防亚像素白缝，不是黑线）
  - 实心线带层：CNN 真轮廓加粗成 2px 宽闭合深色色带，打印能挤出、找回发丝五官
  - 线稿细线层：默认关闭（1~2px 线打印挤不出料），改 EMIT_LINE_LAYER=1 可恢复，仅供当图片看

v7.27.0 加固（自研借鉴 Lumina-IMTVec v1.0.2）：
  - 断线接上：沿线的走向找断头并补齐，打印头发不再断成两截；
  - 直角封口：斜角相接的色带补成横平竖直，切片软件认得出闭合色片；
  - 放大后锚色：小图放大时把整体明暗/冷暖调回原图，肤色不跑偏。

v7.28.0 精修（用户反馈「阴影处不该有线、大腿白点多」）：
  - 线带加 AI 把握度门槛（BAND_HEAT_MIN=0.40）：软阴影/背景水印上的弱线不再
    变成深色带，只留头发、五官这类真轮廓；
  - 色块图消除孤立针尖亮点（面积<=10px 且明显比周围亮），保留眼高光等大块亮部。

v7.29.0 自适应（用户反馈「固定门槛对淡线图太狠」）：
  - 线带门槛不再一刀切：先看这张图最清楚的一批线有多清楚，线条淡的图自动
    降到 0.22~0.40 之间，淡色徽章/照片类轮廓找回来，清楚图仍维持 0.40 不勾脏线。

v7.30.0 边界顺滑（用户反馈「色块边缘毛糙、边界线一直有」）：
  - 只把色块边界附近的像素轻度模糊后归回原色板，小台阶/碎斑被邻色吞掉，
    发丝、高光串和枪身细字保留；单纯加大 vtracer 滤碎块会吃字，故不采用。
"""

from __future__ import annotations

import io
import math
import os
import re
import base64
import tempfile
import time

import numpy as np
import cv2

import core

# ==================== 参数 ====================
# 每个参数都按「管什么 / 调大怎样 / 调小怎样」写清楚，方便日后调。

# 色阶档数：整张图被量化成多少种颜色（就是"用几种颜色的塑料片去叠"）。
# 越大→色阶越细腻、越接近原图，但色片数量暴涨、文件变大、换料次数多；
# 越小→画面越平、越像海报，细节层次变少。
# v7.22.3：112 → 160（厚涂图暗纹不被压成阶梯）。
# v7.26.0：160 → 56。用户按实验对比图选的打印档位：实测同一张图
#   160 档=182 色、56 档=72 色，画质只差 1.5dB（肉眼几乎看不出），
#   但颜色数少一大半，打印时省料、省换色时间。32 档以下才开始明显崩。
BANDS = 56

# 细节专用色数：眼高光、鼻点、嘴线这些小而深/亮的东西，颜色常常在主调色板里
# 找不到对应档，会被糊进周围肤色。这里给高对比像素单独留一批颜色。
# 越大→小细节颜色越准，但碎点变多；越小→小细节更容易丢；0=关闭。
# v7.26.0：48 → 18，跟主档 56 按 1:3 配套（实验 A 用的同一组设置）。
BANDS_DETAIL = 18

# ===== v7.33.0 按图自动选色数 =====
# 大白话：有的图是「平涂漫画」（大片纯色+粗黑线，如 P5），56 档就够清楚、转得快；
# 有的是「纹理爆炸图」（舞台灯光、蕾丝、玻璃、渐变，如库洛嘉年华），56 档会把
# 渐变压平成色块、看着糊，要升到 144 档才接近嘻嘻宝。这里按图自动挑，不用手动选。
#
# AUTO_BANDS：总开关。1=按图自动（默认）；0=永远用上面的 BANDS/BANDS_DETAIL。
AUTO_BANDS = 1
#
# TEXTURE_BANDS / TEXTURE_DETAIL：判成纹理图时用的档数及其细节档。
# 调大→纹理图颜色更细腻、更接近原图，但转得更慢、文件更大；
# 调小→转得快，但纹理图又会开始糊。
# 定 144/32 的依据：库洛图实测 56 档=74 色（糊）/144 档=202 色（接近嘻嘻宝 144 色）。
TEXTURE_BANDS = 144
TEXTURE_DETAIL = 32
#
# TEXTURE_SCORE_THR：判据阈值——「平坦区里的颜色花样数」占像素的比例。
# 大白话：只看画面上不是轮廓线的地方，数一数有多少种不同颜色。平涂漫画的平坦处
# 就是一大片纯色，花样少；纹理图的平坦处藏着大量渐变、光斑、蕾丝，花样多。
# 调大→只有纹理更狠的图才升档（更保守、更快，但可能漏判）；
# 调小→更多图升档（画质更保险，但转得慢）。
# 定 0.020 的依据：实测库洛=0.043、彩色玻璃窗图=0.074、P5 漫画=0.015、
# 其余 10 张插画全部 ≤0.011；0.020 正好卡在纹理图与平涂图之间，两边都有裕度。
TEXTURE_SCORE_THR = 0.020

# 边缘判定阈值（OKLab 明度梯度）：超过它算「高对比」，用原始像素分配（保住锐利）。
# 越大→只有很硬的边才走锐利路线，更多区域被平滑（更干净，但淡线可能糊）；
# 越小→更多区域保留原始锐利分配（细节多，但边缘更硬、噪点多）。
# v7.22.3：0.40 → 0.18。背景墙纸蝙蝠、裤子暗纹这类"对比度低但形状清晰"的图案，
# 原来被判成平坦区、遭大半径模糊抹平；降门槛让它们也走锐利路线，形状得以保留。
EDGE_THR = 0.18

# 明度权重 / 色度权重：决定「亮暗差异」和「色相差异」哪个更容易被当成不同色块。
# 明度权重调大→更按亮暗分层；色度权重调大→更按颜色分层（更接近人眼感受）。
L_WEIGHT = 1.3
C_WEIGHT = 2.0

# 投票平滑强度（px）：色阶边界被高斯投票拉直的程度。
# 越大→边界越顺滑、越像手画的等值线，但小结构会被抹掉；
# 越小→边界更贴合原图，但容易出锯齿台阶。3.0 是「顺滑又留得住小结构」的点。
VOTE_SIGMA = 3.0

# 开阔区模糊半径（px）：离线条远的地方先模糊再分配，色带才会平滑不留阶梯。
# 越大→大面积渐变越顺、越少色带断层，但过度会糊掉柔和细节；0=关闭该特性。
# v7.22.3：12 → 4。12px 会把背景墙纸纹样、布料细纹整片抹平（用户反馈"花了"）；
# 4px 仍能顺开大面积渐变的色带，但不再连小图案一起糊掉。
BLUR_SIGMA = 4.0

# 贴边模糊半径（px）：离线条很近的地方只轻微模糊，避免把下巴阴影、轮廓阴影糊掉。
# 越大→贴边处也会被平滑（更干净，但可能丢贴边的小阴影）；越小→贴边细节保得越狠。
NEAR_SIGMA = 2.0

# 模糊半径从「贴边值」过渡到「开阔值」的距离区间（px）：
# 离边 4px 内用贴边值，24px 外完全用开阔值，中间线性过渡。
BLUR_RAMP = (4.0, 24.0)

# 碎块合并面积（px）：面积小于它的连通块并入最相似的邻居。
# 越大→画面越干净，但会吃掉小装饰（纽扣、小花瓣）；越小→细节多但噪点碎斑多。
SPECK_AREA = 48
# v7.31.2：量化后做 N 次 3×3 中值（对标签图等价于众数滤波）。实测一张
# 2880×1620 的图量化后有 23.5 万个连通碎片（91% 宽度 ≤2px），这些是椒盐
# 噪声不是画面内容，会把色块切碎、让边缘显毛糙。1 次清 49%、2 次 63%、3 次 69%。
MODE_CLEAN_ITERS = 3

# 碎块保留门限（OKLab 色差）：碎块与邻居色差超过它的，即使很小也保留。
# 这是「眼高光、鼻点」能被留住的原因——它们小但和周围差得多。
# 越大→越倾向保留小亮点（更保真但可能有噪点）；越小→更激进地清掉小点。
SPECK_KEEP_DE = 0.10

# 相邻色档合并门限（OKLab 色差）：颜色几乎一样的两档直接合并。
# 用来抹掉量化在渐变区留下的同心色带（阶梯感）。
# 越大→色带越少越平滑，但层次变少；越小→层次多但可能看出断层。0=不合并。
MERGE_DE = 0.040

# 一组合并后允许的最大颜色跨度（OKLab 色差，0=不限＝旧版无限串联）。
# v7.22.5 起从「整条渐变串成一坨」改成「局部合并」：合并后这一组的颜色
# 从最浅到最深如果超过 MERGE_SPAN，就拒绝这次合并。
# 越大→每组吃得越宽，色块更少文件更小，渐变层次也更少；
# 越小→层次保得越细，但色块和文件变大。0.025 实测：渐变图层次翻倍、
# 网点图不再被压平（网点图反而 +10dB）。
MERGE_SPAN = 0.025

# ---- 线稿层参数 ----
# 线片段最小面积（px）：小于它的 CNN 线当噪点删掉。越大→线越干净但丢细发丝。
MIN_LINE_PX = 12

# 线稿粗细（工作网格 px）：越大越清晰、但过粗会糊住细节。
LINE_WIDTH = 2.4

# 彩色线分组数：线层按原图色聚成 N 组。越大线色越接近原图，但文件更大。
LINE_COLOR_GROUPS = 48

# 彩色线饱和度增强倍数：1.0=原色不动。1.5 让暗光下的粉线回到可见。
LINE_SAT_BOOST = 1.5

# 线稿最短长度（px）：短于它的碎线丢掉。8 能保住细发丝又不留噪点短线。
LINE_MIN_LEN = 8

# ---- 高光噪点过滤（深色区域白点/白圈的根因）----
# 现象：CNN 会把头发上的高光纹理也当成"线"提出来，取色是浅色，
#       画到深色头发上就成了一堆白点、白色小圈圈。
# 判据：一条线自身比 LINE_HL_L 亮、而它周围底色比 LINE_HL_BG 暗，
#       就判定为"亮线落在暗区 = 高光误检"，整条线删掉。
# 越大/越低 → 触发删除的条件越苛刻，保留的线越多（白点可能残留）；
# 越低/越高 → 删得越狠（白点干净，但极少数贴着暗底的真浅线可能一起被删）。
LINE_HL_L = 0.52      # 线亮度门槛(0~1)：线自身超过它才算"浅色线"
LINE_HL_BG = 0.42     # 背景亮度门槛(0~1)：周围底色低于它才算"暗区"
LINE_HL_R = 6         # 采样底色时离线的距离(px)：越大看得越远、越不被线本身干扰
LINE_HL_SAT = 70      # 饱和度上限(0~255)：线饱和度低于它才算"灰白高光"。
                      # 加这一条是为了保住粉线/金线——它们也亮，但饱和度高，不是白点。
                      # 越大→越多亮线被当白点删（粉线风险升高）；越小→只删最灰白的。

# ---- 纹理线过滤（金属拉丝/布料排线被误当线稿，画面显脏显糊的根因）----
# 引擎先量化出色块再提线，真轮廓一定落在色块交界处。若一条线大部分躺在
# 同一色块内部，它就是材质纹理而非轮廓，留着会让画面脏。
# 【实测无效，默认关闭 0】两种判据都试过：
#   ①"线是否落在色块边界上"—— 色块有 160 档、边界带覆盖 33% 画面，
#      线稿本来就从梯度处提，几乎所有线 frac≈1.00，删不掉任何一条；
#   ②"线两侧色差"—— 金属拉丝/排线本身就有明暗色差（中位 0.72），
#      与真轮廓的色差分布重叠，阈值 0.16 只能删 3%，且会误删细节线。
# 结论：纹理线与轮廓线在像素统计上不可分，属于本引擎架构的已知边界。
LINE_ON_BOUNDARY = 0.0    # 0=关闭。只有找到新的可分特征时才值得重新开启。

# ---- 双模式自动切换（v7.23.0）----
# 本引擎有两种底色做法：
#   ① 纯矢量色块（老路线）：整个 SVG 都是数学图形，无限放大不糊；
#      但柔和渐变会被切成一圈圈硬色块，放大看出色带。
#   ② 嵌平滑底图（新路线）：底色用原图压成的小图垫在下面，线稿仍是矢量；
#      渐变完美平滑、文件还更小；但底色是位图，无限放大最终会糊。
# 程序按「线覆盖率」自动选：线条少（<阈值）说明是渐变/徽章类图，走②；
# 线条多说明是网点/厚涂/线稿类图，走①（这类图本来就没有渐变硬边问题，
# 且更需要放大不糊）。
# 越大→更多图走嵌底图（画质更平滑但更多图不是纯矢量）；
# 越小→更多图走纯矢量（更保"无限放大不糊"但渐变图会有硬边）。
SOFT_BG_RATIO = 1.0       # 线覆盖率阈值(%)。仅嵌底图模式用，打印模式不生效。
SOFT_BG_JPEG_Q = 90       # 嵌底图图片质量(1~100)。仅嵌底图模式用，打印模式不生效。
# v7.24.0：本产品用途是 3D 打印叠色——切片软件读不了 SVG 里的 <image> 位图，
# 渐变图一旦嵌底图，打印时那层颜色直接丢失。故默认关掉，全程纯矢量色块。
# 回滚：改成 1 可恢复老双模式（只适合当图片看，不适合打印）。
SOFT_BG_ENABLED = 0       # 3D 打印叠色必须为 0：绝不嵌位图，所有图都走纯色块。

# ---- 3D 打印叠色：输出层控制（v7.24.0）----
# 打印机一层塑料一条线堆料，没有"描边"概念：CNN 提取的彩色细线（1~2px）
# 打出来要么细到挤不出、要么翘成一根根塑料丝，费料还破坏画面 → 不输出。
# 色块层每块都是闭合实心 path，对应一枚"色片"，这才是打印要的；补缝层保留，
# 让相邻色块略微重叠、打印不留白缝。
# 回滚：改成 1 可恢复线稿层（只适合当图片看）；打印必须保持 0。
EMIT_LINE_LAYER = 0

# ---- 补缝层参数 ----
# 每个色块向外描边的宽度（工作网格 px），描边色=该块自身颜色。
# 只用来盖住相邻色块之间的亚像素白缝，颜色一样所以看不出描边。
# 越大→缝盖得越彻底，但色块会略微变胖；0=关闭。
# v7.22.2：重新开启，但改成"直接在色块 path 上加同色细描边"，
# 不再单独生成空心描边层；宽度很细 + 跳过近白块，所以不会在白底图勾出毛线团。
# 0.30 是实测平衡点：盖得住亚像素白缝，画质仅降 0.12dB（0.7 会降 0.63dB）。
GAP_W = 0.3

# 跳过描边的近白块亮度门槛(0~1)：比它亮的色块不描边。
# 白块之间漏的是白缝、本来就看不出来，描边只会在浅色图上勾出犬牙乱线。
# 越大→更多浅色块也描边（白底图乱线风险升高）；越小→更多浅块跳过。
GAP_SKIP_LIGHT = 0.90

# ---- 实心线带（v7.26.0，用户实验 B 选定的"加轮廓"方案）----
# 之前打印版把 CNN 细线整层关掉，因为 1~2px 的线打出来挤不出料。
# 这里换一种做法：把"真轮廓线"加粗成一条有宽度的实心色带，变成闭合的
# 深色色片，切片软件能直接打印，头发丝、五官轮廓因此能找回来。
#
# SOLID_BAND_PX = 线带宽度（工作网格 px，相当于"深色塑料线画多粗"）。
#   2px 是用户看对比图后定的：1px 太细打印容易断；3px 以上颜色覆盖太多、
#   画面变脏。调大→轮廓更粗更醒目、但深色料用得多；调小→更轻但可能打不出。
# SOLID_BAND_COLOR = 线带颜色。用实验对比图同款深棕 #2a2118，
#   相当于"多备一卷深色料"，轮廓才压得住底下 72 种色片。
# EMIT_SOLID_BAND = 总开关。1=输出（打印版默认）；0=回到纯色块（不推荐）。
# v7.32.0：默认关闭。实测在自带黑描边的漫画图上，CNN 线带是在原线之上
# 再叠一条 2px 深色带，只会把线加粗、让画面发闷；而且它要 89 秒
# （提线 + 补 2272 处断口），占总耗时 33%。原图本身没有描边的写实图
# 才需要它——那种情况把这里改成 1 即可。
EMIT_SOLID_BAND = 0
# v7.32.0：像素数超过这个值就跳过打印体检（它只产报告、不改 SVG）。
# 实测 2623×1728 的图这一项要 60 秒，占大图总耗时 23%。
PRINTCHECK_SKIP_PX = 2_400_000
SOLID_BAND_PX = 2
SOLID_BAND_COLOR = "#2a2118"

# 密集线保护（v7.26.0 实测必需）：眼睛、嘴巴、衣褶这类地方线挤在一起，
# 每根都加粗到 2px 就会连成黑块糊住五官。这里数 5×5 小格子里有几根线：
# 超过 SOLID_BAND_DENSE 根就保持原细线不膨胀，只有稀疏的真轮廓才加粗。
# 调大→越多地方加粗（轮廓醒目但可能糊脸）；调小→越多地方保持细（五官更安全）。
# 注意：一根直线穿过 5×5 小格子本身就有约 5 个点，所以门槛必须高于 5；
# 9 是实测平衡点：单根发丝/外轮廓照常加粗，交叉成团的五官细节不被糊住。
SOLID_BAND_DENSE = 9
SOLID_BAND_DENSE_K = 5

# ---- v7.27.0：借鉴 Lumina-IMTVec 的三项自研改进 ----
# BRIDGE_GAP = 一根线断口最多接多远（工作网格 px，相当于"断点之间最多隔几个像素"）。
#   调大→接上更多断口、轮廓更连续，但可能误把旁边两根线连起来；
#   调小→更安全，但断口留着、打印时头发会断开。
#   8 是实测值：竞品按它两倍超分画布用 10×倍率（约 18px），我们的画布只有
#   1600px 宽，按比例缩放后约 7~8px；实测接上 223 处、端点从 736 降到 507，
#   没有把眼睛/嘴巴附近乱连。设 0 = 关闭接断。
BRIDGE_GAP = 8

# BAND_4CONN = 对角封口开关。斜着走的色块边缘只在对角碰到一个点，
#   切片软件可能把它当成没闭合的断线；补成横平竖直后 100% 闭合。
#   1=开（推荐，全自动无旋钮）；0=关。
BAND_4CONN = 1

# 放大后锚回原色（只对小图生效，原图比工作画布窄时才会放大）：
# ANCHOR_AFTER_UP = 总开关；ANCHOR_MIX = 锚回多少（0~1）。
#   调大→颜色更像原图，但可能把放大修出的细节一同抹掉；
#   调小→保留更多放大细节，但肤色可能还是偏白。
#   0.8 是实测值：两张小图色块画质分别 +1.8dB / +0.24dB；
#   竞品那套 OKLab 限幅用到我们这种普通放大反而降分，所以没照抄。
ANCHOR_AFTER_UP = 1
ANCHOR_MIX = 0.8

# ---- v7.28.0：线带只画真轮廓 + 去掉针尖白点 ----
# BAND_HEAT_MIN = AI 对一根线的"把握程度"最高门槛（0~1），也是图片线条清楚时用的值。
#   调大→只画最有把握的真轮廓，背景装饰/软阴影上的脏线消失，但轮廓会变淡；
#   调小→更多细线变成深色带，轮廓醒目但软阴影和羽毛纹理会被勾出脏线。
#   0.40 是实测平衡点：白色蝙蝠水印、胸口阴影上的线基本没了，头发和五官轮廓还在。
#   旧版没这道门槛（相当于 0.12），所以阴影区全是线，看着脏。
BAND_HEAT_MIN = 0.40

# ---- v7.29.0：门槛按每张图自动调，不再一刀切 ----
# 之前的固定 0.40 对线条清楚的动漫图刚好，但遇到线条本身就淡的图（例如淡蓝色
# 徽章），会把本就微弱的轮廓几乎全部丢掉。现在先看这张图"最清楚的那一批线有多
# 清楚"，再按下面的比例自动把门槛拉低；图片线条清楚时门槛仍回到 0.40。
# AUTO_BAND_THR = 总开关。1=自动（推荐）；0=始终用 BAND_HEAT_MIN。
# AUTO_BAND_Q = 取线概率的第几成当参照（90 = 最清楚的那批线）。
#   调大→只看极少数最清楚的线，门槛会更低、线更多；调小→门槛更高、更保守。
# AUTO_BAND_SCALE = 参照值打几折。0.80 是实测值：清楚图≈0.40 不变，淡线图≈0.25。
#   调大→门槛更高更干净但淡图轮廓又变少；调小→轮廓更多但阴影脏线可能回来。
# AUTO_BAND_MIN = 门槛下限，防止极淡的图把门槛降过头、满屏脏线。
#   调大→更干净但淡图可能还是没线；调小→淡图线更多但可能勾出噪点。
AUTO_BAND_THR = 1
AUTO_BAND_Q = 90
AUTO_BAND_SCALE = 0.80
AUTO_BAND_MIN = 0.22

# 去掉色块里"孤立的针尖亮点"（原图噪点被当成高光留下的小白点）：
# DEWHITE_MAX_PX = 最多消掉多大面积的小亮点（工作网格像素）。
#   调大→更多白点消失，但可能误删很小的真高光；调小→更安全但白点留着。
# DEWHITE_DE = 与周围颜色差多少才算"孤立点"（OKLab 色差）。
#   调大→只消掉对比强烈的小点；调小→连轻微亮点也抹平。
# 10 / 0.08 实测：一张图改掉约 1 万像素（占全图 0.3%），眼高光和亮纹不受影响。
DEWHITE_MAX_PX = 10
DEWHITE_DE = 0.08

# ---- v7.30.0：色块边界顺滑（解决"边缘毛糙/像锯齿"）----
# 问题根因：图被切成 56 档色阶后，每种颜色沿像素格子走，边界会出现一个个
# 小台阶和碎斑；单纯加大 vtracer 的滤碎块会把枪身细字也一起吃掉。
# 做法：把边界附近的像素轻微模糊一下，再归回原本调色板里最接近的颜色——
# 色块内部不动，只在边缘把"跨了一格"的像素拉回它真正该属于的色块。
# EDGE_SMOOTH = 总开关。1=开（推荐）；0=退回硬边。
# EDGE_SMOOTH_SIGMA = 模糊半径（相当于"把边界抹平多少"）。
#   调大→边缘更顺，但细字/发丝会慢慢变淡；调小→细节更全但毛刺留着。
#   0.7 是三张图实测的平衡点：发丝和高光串保留，碎斑明显减少。
EDGE_SMOOTH = 1
EDGE_SMOOTH_SIGMA = 0.7

# 内部工作画布宽度（px）：越大色块边界越精细但越慢；越小越快但细节少。
# 1600 是「细节够 + 20~30 秒出结果」的平衡点。
# 注意：原图比它窄时会被放大到 1600。放大本身能让边界更精细，但**必须用
# 平滑插值**（LANCZOS），用 INTER_AREA 放大（它只适合缩小）会出块状锯齿。
# v7.32.0：工作分辨率改成「跟随原图，设上限」。
# 原来固定 1600——原图 2623×1728 会被缩到 1600（丢 39% 像素），
# 路径坐标按 1600 网格算，再按 2623 显示 → 放大 1.64 倍渲染，
# 曲线精度不够，看起来就是「糊」。实测 WORK_W=2623 时 path 3230→5830、
# 色数 392→726，细节肉眼可见地回来。
WORK_W = 0                 # 0 = 跟随原图；>0 = 强制该宽度（旧行为）
MAX_WORK_W = 2600          # 跟随原图时的宽度上限（再大耗时吃不消）

_FILL_HEX = re.compile(r'fill="(#[0-9a-fA-F]{6})"')


def _load_rgb(src):
    """读成 RGB 三通道，并且把「透明」真正当透明处理。

    为什么必须这样做：有些 PNG 是「擦掉但没清干净」的——像素被标成
    alpha=0（看不见），底下的 RGB 却还留着深色（例：蓝徽章圆外藏着一圈
    看不见的深蓝）。直接 convert("RGB") 会把这种看不见的颜色当成真内容，
    描出来的 SVG 就会凭空多出原图没有的弧线/色块。
    正确做法：按 alpha 把图贴到白底上，看不见的地方就是白。
    同时做 EXIF 方向校正（手机拍的竖图不校正会躺倒）。
    """
    from PIL import Image as _I
    from PIL import ImageOps as _IO

    with _I.open(src) as im:
        im = _IO.exif_transpose(im)
        has_alpha = im.mode in ("RGBA", "LA", "PA") or (
            im.mode == "P" and "transparency" in im.info)
        if has_alpha:
            im = im.convert("RGBA")
            base = _I.new("RGB", im.size, (255, 255, 255))
            base.paste(im, mask=im.getchannel("A"))
            return np.asarray(base)
        return np.asarray(im.convert("RGB"))


# ==================== 色阶量化核心 ====================

def anchor_lab_tone(rgb, work, mix=ANCHOR_MIX):
    """放大后把「大方向的颜色」锚回原图，只保留放大修出的细节。

    做法：把放大图缩回原尺寸，看每个位置的颜色和原图差多少，
    再把这个差值平滑地铺回大图，按 mix 的比例加回去。
    这样细节仍是放大后的，整体明暗/冷暖却不会跑偏（尤其是肤色）。
    只在小图放大的路径调用；缩小或原尺寸不调用。
    """
    if not ANCHOR_AFTER_UP or mix <= 0:
        return work
    try:
        oh, ow = rgb.shape[:2]
        small = cv2.resize(work, (ow, oh), interpolation=cv2.INTER_AREA)
        a = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB).astype(np.float32)
        b = cv2.cvtColor(small, cv2.COLOR_RGB2LAB).astype(np.float32)
        big = cv2.resize(a - b, (work.shape[1], work.shape[0]),
                         interpolation=cv2.INTER_CUBIC)
        wl = cv2.cvtColor(work, cv2.COLOR_RGB2LAB).astype(np.float32)
        return cv2.cvtColor(np.clip(wl + mix * big, 0, 255).astype(np.uint8),
                            cv2.COLOR_LAB2RGB)
    except Exception:
        return work


def _oklab_w(rgb_u8):
    """sRGB(0~255) → 加权 OKLab（明度×L_WEIGHT，色度×C_WEIGHT）。"""
    import color as clr
    flat = rgb_u8.reshape(-1, 3).astype(np.float32) / 255.0
    lab = clr.srgb_to_oklab(flat).astype(np.float32)
    lab[:, 0] *= L_WEIGHT
    lab[:, 1] *= C_WEIGHT
    lab[:, 2] *= C_WEIGHT
    return lab


def _fit_palette(lab_w, k, sample=200_000, mask=None):
    """在加权 OKLab 空间做 k-means，得到 k 档调色板。"""
    pts = lab_w[mask.ravel()] if mask is not None else lab_w
    if len(pts) < k * 4:
        return None
    if len(pts) > sample:
        idx = np.random.default_rng(7).choice(len(pts), sample, replace=False)
        pts = pts[idx]
    crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 40, 1e-4)
    _, _, cen = cv2.kmeans(pts, k, None, crit, 2, cv2.KMEANS_PP_CENTERS)
    return cen.astype(np.float32)


def _assign(lab_w, cen):
    """每个像素归到最近的调色板档。用矩阵乘代替 (N,k,3) 差值数组，省内存。"""
    c = np.ascontiguousarray(cen, np.float32)
    cn = (c * c).sum(1)
    out = np.empty(len(lab_w), np.int32)
    step = 1_000_000
    for s in range(0, len(lab_w), step):
        out[s:s + step] = (cn[None, :] - 2.0 * (lab_w[s:s + step] @ c.T)).argmin(1)
    return out


def _edge_strength(lab_w, hw):
    """OKLab 明度的局部梯度（膨胀一点，让边缘判定更稳）。"""
    L = lab_w[:, 0].reshape(hw).astype(np.float32)
    gx = cv2.Sobel(L, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(L, cv2.CV_32F, 0, 1, ksize=3)
    return cv2.dilate(np.hypot(gx, gy), np.ones((3, 3), np.uint8))


def _masked_blur(rgb, low, sigma):
    """只用「非边缘」像素做归一化卷积，避免线条的深色渗进皮肤。"""
    m = cv2.dilate((~low).astype(np.uint8), np.ones((5, 5), np.uint8)) == 0
    mf = m.astype(np.float32)
    num = cv2.GaussianBlur(rgb.astype(np.float32) * mf[..., None], (0, 0), sigma)
    den = cv2.GaussianBlur(mf, (0, 0), sigma)[..., None]
    return np.clip(np.where(den > 1e-3, num / np.maximum(den, 1e-3),
                            rgb.astype(np.float32)), 0, 255).astype(np.uint8)


def _adaptive_blur(rgb, low, sigma, near_sigma=NEAR_SIGMA, ramp=BLUR_RAMP):
    """离边缘越远模糊越大：开阔区得到平滑色带，贴边处保住真实阴影。"""
    from scipy import ndimage as ndi
    d = ndi.distance_transform_edt(low)
    w = np.clip((d - ramp[0]) / (ramp[1] - ramp[0]), 0, 1)[..., None].astype(np.float32)
    near = _masked_blur(rgb, low, near_sigma).astype(np.float32)
    if sigma <= 0:
        return np.clip(near, 0, 255).astype(np.uint8)
    far = _masked_blur(rgb, low, sigma).astype(np.float32)
    return np.clip(near * (1 - w) + far * w, 0, 255).astype(np.uint8)


def _soft_vote(labels, sigma, mask=None):
    """高斯加权多数投票：每个色档做一张模糊图，逐像素取胜出者。
    这一步把锯齿状色阶边界拉成平滑等值线 —— 是「干净」的主要来源。"""
    if sigma <= 0:
        return labels
    from scipy import ndimage as ndi
    H, W = labels.shape
    pad = int(math.ceil(sigma * 3.5)) + 2
    boxes = ndi.find_objects(labels + 1)
    best = np.full(labels.shape, -1.0, np.float32)
    out = labels.copy()
    m_f = None if mask is None else mask.astype(np.float32)
    for c in np.unique(labels if mask is None else labels[mask]):
        c = int(c)
        if c < 0 or c >= len(boxes) or boxes[c] is None:
            continue
        sy, sx = boxes[c]
        y0, y1 = max(0, sy.start - pad), min(H, sy.stop + pad)
        x0, x1 = max(0, sx.start - pad), min(W, sx.stop + pad)
        ind = (labels[y0:y1, x0:x1] == c).astype(np.float32)
        if m_f is not None:
            ind *= m_f[y0:y1, x0:x1]
        p = cv2.GaussianBlur(ind, (0, 0), sigma)
        bsub = best[y0:y1, x0:x1]
        upd = p > bsub
        if mask is not None:
            upd &= mask[y0:y1, x0:x1]
        osub = out[y0:y1, x0:x1]
        osub[upd] = c
        bsub[upd] = p[upd]
        out[y0:y1, x0:x1] = osub
        best[y0:y1, x0:x1] = bsub
    return out


def _label_by_value(labels):
    """按「同值且 4 连通」打标签。
    OpenCV 的 connectedComponents 只看非零、不看值，直接把标签图喂进去会把整图当一个块，
    所以必须逐类做二值连通标记再拼接。"""
    out = np.zeros(labels.shape, np.int64)
    off = 0
    for c in np.unique(labels):
        m = (labels == c)
        n, lb = cv2.connectedComponents(m.astype(np.uint8), connectivity=4)
        sel = lb > 0
        out[sel] = lb[sel] + off
        off += int(n) - 1
    return out, off


def _merge_specks(labels, lab_w, max_area=SPECK_AREA, keep_de=SPECK_KEEP_DE, iters=2):
    """小碎块并入最相似邻居；色差超过 keep_de 的保留（眼高光、鼻点等小但重要的点）。"""
    n_reg = 0
    for _ in range(iters):
        reg, n_reg = _label_by_value(labels)
        sizes = np.bincount(reg.ravel(), minlength=n_reg + 1)
        small = sizes < max_area
        small[0] = False
        if not small[reg].any():
            break
        n_cls = int(labels.max()) + 1
        # 统计「碎块 → 邻居色类」的票数（纯 numpy 排序聚合）
        rr_l, oo_l = [], []
        for dy, dx in ((0, 1), (1, 0)):
            a = labels[:(-1 if dy else None), :(-1 if dx else None)].ravel()
            b = labels[(1 if dy else 0):, (1 if dx else 0):].ravel()
            ra = reg[:(-1 if dy else None), :(-1 if dx else None)].ravel()
            rb = reg[(1 if dy else 0):, (1 if dx else 0):].ravel()
            m1 = (a != b) & small[ra]
            if m1.any():
                rr_l.append(ra[m1]); oo_l.append(b[m1])
            m2 = (a != b) & small[rb]
            if m2.any():
                rr_l.append(rb[m2]); oo_l.append(a[m2])
        if not rr_l:
            break
        rr = np.concatenate(rr_l).astype(np.int64)
        oo = np.concatenate(oo_l).astype(np.int64)
        uq, cnt = np.unique(rr * (n_cls + 1) + oo, return_counts=True)
        r_of, nb_of = uq // (n_cls + 1), uq % (n_cls + 1)
        order = np.lexsort((cnt, r_of))
        r_s, nb_s = r_of[order], nb_of[order]
        cutp = np.flatnonzero(np.diff(r_s)) + 1
        ends = np.concatenate([cutp, [len(r_s)]]) - 1
        best_rid, best_nb = r_s[ends], nb_s[ends]

        cnt_all = np.bincount(labels.ravel(), minlength=n_cls).astype(np.float64)
        cen = np.stack([np.bincount(labels.ravel(), lab_w[:, i], minlength=n_cls)
                        for i in range(3)], 1) / np.maximum(cnt_all, 1)[:, None]
        # 每个连通块自己属于哪个色类（众数）
        own_key = reg.ravel().astype(np.int64) * (n_cls + 1) + labels.ravel()
        ouq, ocnt = np.unique(own_key, return_counts=True)
        o_r, o_c = ouq // (n_cls + 1), ouq % (n_cls + 1)
        o_ord = np.lexsort((ocnt, o_r))
        o_r, o_c = o_r[o_ord], o_c[o_ord]
        o_cut = np.flatnonzero(np.diff(o_r)) + 1
        o_ends = np.concatenate([o_cut, [len(o_r)]]) - 1
        own_map = np.zeros(n_reg + 1, np.int32)
        own_map[o_r[o_ends]] = o_c[o_ends]

        # 用查找表一次写回（逐块 labels[reg==rid] 是每块一次全图比较，会卡死）
        rep = np.zeros(n_reg + 1, np.int64)
        for rid, tgt in zip(best_rid.tolist(), best_nb.tolist()):
            own = int(own_map[rid])
            if tgt == own:
                continue
            if float(np.linalg.norm(cen[own] - cen[tgt])) <= keep_de:
                rep[rid] = tgt + 1
        mrep = rep[reg] > 0
        if not mrep.any():
            break
        labels[mrep] = rep[reg][mrep] - 1
    return labels


def _merge_close_classes(labels, lab_w, thresh=MERGE_DE, span=MERGE_SPAN):
    """把颜色几乎一样的相邻色档合并，抹掉量化在渐变区留下的同心色带。

    v7.22.5 关键改动：加「组内颜色跨度上限 span」。
    旧版一路 union-find 串下去，渐变 1-2-3-4…每对差都小于 thresh，于是整条
    渐变被串成一坨压平成 1 色（柔和渐变丢失的根因）；网点图也会被压平。
    现在合并前检查「合并后这一组最浅到最深差多少」，超过 span 就拒绝合并，
    于是渐变被切成若干段，每段约 span 宽，层次保住。
    span<=0 时退回旧的无限串联行为（仅作对照用）。
    """
    n = int(labels.max()) + 1
    if n < 2 or thresh <= 0:
        return labels
    cnt = np.bincount(labels.ravel(), minlength=n).astype(np.float64)
    cen = np.stack([np.bincount(labels.ravel(), lab_w[:, i], minlength=n)
                    for i in range(3)], 1) / np.maximum(cnt, 1)[:, None]
    pl = []
    for dy, dx in ((0, 1), (1, 0)):
        a = labels[:(-1 if dy else None), :(-1 if dx else None)]
        b = labels[(1 if dy else 0):, (1 if dx else 0):]
        diff = a != b
        if diff.any():
            pa, pb = a[diff].astype(np.int64), b[diff].astype(np.int64)
            lo, hi = np.minimum(pa, pb), np.maximum(pa, pb)
            pl.append((lo << 32) | hi)
    if not pl:
        return labels
    e = np.unique(np.concatenate(pl))
    ea, eb = (e >> 32).astype(np.int32), (e & 0xFFFFFFFF).astype(np.int32)
    dE = np.linalg.norm(cen[ea] - cen[eb], axis=1)
    parent = np.arange(n, dtype=np.int32)

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    area = cnt.copy()
    # 每一组当前的颜色包围盒（下界 / 上界），用来算「组内跨度」
    lo_c = cen.copy()
    hi_c = cen.copy()
    for idx in np.argsort(dE):
        if dE[idx] >= thresh:
            break
        ra, rb = find(int(ea[idx])), find(int(eb[idx]))
        if ra != rb:
            if area[ra] < area[rb]:
                ra, rb = rb, ra
            if span > 0:
                nlo = np.minimum(lo_c[ra], lo_c[rb])
                nhi = np.maximum(hi_c[ra], hi_c[rb])
                if float(np.linalg.norm(nhi - nlo)) > span:
                    continue          # 合并后色跨度过大 → 拒绝，保住层次
            else:
                nlo, nhi = lo_c[ra], hi_c[ra]
            parent[rb] = ra
            area[ra] += area[rb]
            lo_c[ra], hi_c[ra] = nlo, nhi
    for i in range(n):
        if parent[i] != i:
            parent[i] = find(i)
    out = parent[labels]
    _, inv = np.unique(out, return_inverse=True)
    return inv.reshape(labels.shape).astype(np.int32)


def auto_bands(rgb):
    """按图挑色数：返回 (主档数, 细节档数, 纹理分数, 人话说明)。

    判据只看「平坦区」（不是轮廓线的地方）里有多少种不同颜色：
    平涂漫画的平坦区是一大片纯色 → 花样少 → 保持 56 档（快）；
    纹理图的平坦区藏着渐变/光斑/蕾丝 → 花样多 → 升到 144 档（清楚）。
    采样固定在 640px 宽，只花零点几秒，不描摹、不调模型。
    任何异常都回退到固定档，保证转换不崩。
    """
    if not AUTO_BANDS:
        return BANDS, BANDS_DETAIL, 0.0, "固定 %d 档" % BANDS
    try:
        h, w = rgb.shape[:2]
        sw = 640
        sh = max(1, int(round(h * sw / float(w))))
        small = cv2.resize(rgb, (sw, sh), interpolation=cv2.INTER_AREA)
        # 颜色粗化到 32 级/通道：JPEG 那种 ±1~2 的噪点不会算成新花样
        q = small.astype(np.uint16) >> 3
        code = ((q[:, :, 0].astype(np.int32) << 10)
                | (q[:, :, 1].astype(np.int32) << 5)
                | q[:, :, 2].astype(np.int32))
        lab = _oklab_w(small)
        L = lab[:, 0].reshape(sh, sw).astype(np.float32)
        gx = cv2.Sobel(L, cv2.CV_32F, 1, 0, ksize=3)
        gy = cv2.Sobel(L, cv2.CV_32F, 0, 1, ksize=3)
        g = np.hypot(gx, gy)
        flat = g < 0.15
        nf = int(flat.sum())
        score = float(len(np.unique(code[flat]))) / max(nf, 1) if nf else 0.0
        if score >= TEXTURE_SCORE_THR:
            return (TEXTURE_BANDS, TEXTURE_DETAIL, score,
                    "纹理丰富（%.3f）→ 自动升 %d 档" % (score, TEXTURE_BANDS))
        return (BANDS, BANDS_DETAIL, score,
                "平涂为主（%.3f）→ 保持 %d 档" % (score, BANDS))
    except Exception:
        return BANDS, BANDS_DETAIL, 0.0, "自动判据异常，回退 %d 档" % BANDS


def posterize(rgb, progress=None, return_maps=False, bands=None, detail=None):
    """把一张 sRGB 图量化成「色阶标签图」，返回 (标签图, 用到的档数)。

    return_maps=True 时额外返回 (labels, pal)：铺色用的色块索引图 + 每档颜色，
    供渐变填充模块（gradfit）按色块拟合渐变。
    """
    h, w = rgb.shape[:2]
    lab_w = _oklab_w(rgb)
    # v7.33.0：档数可由调用方（自动判据）指定；不传就用全局常量，兼容老调用。
    _bands = BANDS if bands is None else int(bands)
    _detail = BANDS_DETAIL if detail is None else int(detail)

    if progress:
        progress("分析画面边缘…")
    edges = _edge_strength(lab_w, (h, w)) > EDGE_THR

    if progress:
        progress("建立 %d 档调色板…" % _bands)
    cen = _fit_palette(lab_w, _bands)
    if cen is None:
        raise RuntimeError("颜色种类太少，无法量化")
    if _detail and edges.any():
        cd = _fit_palette(lab_w, _detail, mask=edges)
        if cd is not None:
            cen = np.concatenate([cen, cd], 0)

    if progress:
        progress("分配色阶…")
    raw = _assign(lab_w, cen).reshape(h, w)
    low = ~edges
    if BLUR_SIGMA > 0 and low.any():
        if progress:
            progress("平滑色带（%d 档投票）…" % len(cen))
        smooth_rgb = _adaptive_blur(rgb, low, BLUR_SIGMA)
        smooth = _assign(_oklab_w(smooth_rgb), cen).reshape(h, w)
        base = np.where(low, smooth, raw)
        labels = np.where(low, _soft_vote(base, VOTE_SIGMA, low), raw)
    else:
        labels = _soft_vote(raw, VOTE_SIGMA)

    if progress:
        progress("清理碎块…")
    if SPECK_AREA > 0:
        labels = _merge_specks(labels, lab_w, SPECK_AREA, SPECK_KEEP_DE)
    if MERGE_DE > 0:
        labels = _merge_close_classes(labels, lab_w, MERGE_DE, MERGE_SPAN)
    if MODE_CLEAN_ITERS > 0:
        if progress:
            progress("清理量化碎片（%d 次众数滤波）…" % MODE_CLEAN_ITERS)
        _u8 = labels.astype(np.uint8)
        for _ in range(int(MODE_CLEAN_ITERS)):
            _u8 = cv2.medianBlur(_u8, 3)
        labels = _u8.astype(labels.dtype)

    # 每档颜色取源图该档像素的中位数（不用调色板原色，避免整体偏色）
    #
    # v7.31.2「单区唯一纯色」：先算一次中位数当锚点，再只保留离锚点最近的
    # 60% 像素重新求中位数。这一档里混着大量「边缘 1~2px 的抗锯齿像素」——
    # 它们的颜色偏向相邻色块，直接求中位数会把整档往邻居拉（脸颊染粉、
    # 眼白发灰都是这个来源）。截尾重算只剔除边缘污染，不影响主体色。
    n_lab = int(labels.max()) + 1
    flat_l, flat_s = labels.ravel(), rgb.reshape(-1, 3)
    order = np.argsort(flat_l, kind="stable")
    sl, ss = flat_l[order], flat_s[order]
    b = np.searchsorted(sl, np.arange(n_lab + 1))
    pal = np.zeros((n_lab, 3), np.uint8)
    for c in np.unique(labels):
        seg = ss[b[c]:b[c + 1]]
        if not len(seg):
            continue
        med = np.median(seg, 0)
        if len(seg) >= 64:
            d = np.abs(seg.astype(np.float32) - med).sum(1)
            keep = d <= np.percentile(d, 60)
            if keep.sum() >= 16:
                med = np.median(seg[keep], 0)
        pal[c] = med
    if return_maps:
        return pal[labels], int(len(np.unique(labels))), labels, pal
    return pal[labels], int(len(np.unique(labels)))


# ==================== 线稿层 ====================

def strip_isolated_bright(fill, max_area=DEWHITE_MAX_PX, de_thr=DEWHITE_DE):
    """把色块图里「孤立的针尖亮点」改成周围颜色，保留大块高光。

    动漫图常有扫描噪点被量化成 1~10 像素的小白点，放大后就是一片针尖。
    判据：比周围亮、颜色差够大、而且面积很小——三条同时满足才改。
    眼高光/衣服亮纹面积都大得多，所以不会被误删。
    返回 (新色块图, 改掉多少像素)。
    """
    try:
        import color as _clr
        lab = _clr.srgb_to_oklab(fill.astype(np.float32) / 255.0)
        med_rgb = cv2.medianBlur(fill, 7)
        med_lab = _clr.srgb_to_oklab(med_rgb.astype(np.float32) / 255.0)
        cand = ((lab[..., 0] - med_lab[..., 0]) > 0.015) & (
            np.linalg.norm(lab - med_lab, axis=2) > de_thr)
        n, labels, stats, _ = cv2.connectedComponentsWithStats(
            cand.astype(np.uint8), 8)
        out = fill.copy()
        changed = 0
        k = np.ones((5, 5), np.uint8)
        h, w = fill.shape[:2]
        for i in range(1, n):
            area = int(stats[i, cv2.CC_STAT_AREA])
            if area < 1 or area > max_area:
                continue
            x = int(stats[i, cv2.CC_STAT_LEFT]); y = int(stats[i, cv2.CC_STAT_TOP])
            bw = int(stats[i, cv2.CC_STAT_WIDTH]); bh = int(stats[i, cv2.CC_STAT_HEIGHT])
            y0, y1 = max(0, y - 4), min(h, y + bh + 4)
            x0, x1 = max(0, x - 4), min(w, x + bw + 4)
            sub = labels[y0:y1, x0:x1] == i
            ring = cv2.dilate(sub.astype(np.uint8), k).astype(bool) & ~sub
            if not ring.any():
                continue
            med = np.median(out[y0:y1, x0:x1][ring], axis=0).astype(np.uint8)
            out[y0:y1, x0:x1][sub] = med
            changed += area
        return out, changed
    except Exception:
        return fill, 0


def smooth_color_edges(fill, sigma=EDGE_SMOOTH_SIGMA):
    """把色块边界附近的小台阶归回邻近色，内部像素不动。

    先找出颜色发生变化的边界像素（只占全图约 1/4），把这些像素轻微模糊，
    再归回原调色板里最接近的颜色；这样小碎斑会被邻色吞掉，边界变顺，
    而色块内部的高光、枪身细字这类大块/长条细节不受影响。
    返回 (新色块图, 处理了多少像素, 实际改了多少像素)。
    """
    try:
        k = np.ones((3, 3), np.uint8)
        grad = ((cv2.dilate(fill, k).astype(np.int16)
                 - cv2.erode(fill, k).astype(np.int16)) != 0).any(2)
        if not np.any(grad):
            return fill, 0, 0
        blur = cv2.GaussianBlur(fill, (0, 0),
                                sigmaX=float(sigma), sigmaY=float(sigma))
        pal = np.unique(fill.reshape(-1, 3), axis=0).astype(np.float32)
        flat = blur[grad].astype(np.float32)
        best = np.full(flat.shape[0], 1e9, np.float32)
        idx = np.zeros(flat.shape[0], np.int32)
        for i, c in enumerate(pal):
            d = ((flat - c) ** 2).sum(1)
            take = d < best
            best[take] = d[take]
            idx[take] = i
        out = fill.copy()
        out[grad] = np.rint(pal[idx]).astype(np.uint8)
        return out, int(grad.sum()), int((out != fill).any(2).sum())
    except Exception:
        # 任何异常都不影响主流程，退回硬边色块。
        return fill, 0, 0


def drop_highlight_lines(chains, rgb,
                         line_l=LINE_HL_L, bg_l=LINE_HL_BG,
                         R=LINE_HL_R, sat_max=LINE_HL_SAT):
    """删掉"浅灰白的线 + 落在暗底上"的高光误检线（深色区域白点/白圈根因）。

    CNN 会把头发上的高光纹理也当成线提出来；这些线取色是浅灰白，画到深色块上
    就成了扎眼的白点、小白圈。判据三条同时满足才删：
      1) 线自身亮度 > line_l
      2) 线周围 R px 处的底色亮度 < bg_l
      3) 线自身饱和度 < sat_max（保住粉色/金色这类高饱和的真线）
    返回 (保留的 chains, 删除条数)。任一开关 <=0 视为关闭该项。
    """
    if not chains:
        return chains, 0
    if line_l <= 0 and bg_l <= 0:
        return chains, 0
    h, w = rgb.shape[:2]
    # 亮度与饱和度图
    mx = rgb.max(axis=2).astype(np.float32)
    mn = rgb.min(axis=2).astype(np.float32)
    lumi = (0.2126 * rgb[:, :, 0] + 0.7152 * rgb[:, :, 1]
            + 0.0722 * rgb[:, :, 2]) / 255.0
    sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1) * 255.0, 0)
    R = max(1, int(R))
    keep, ndrop = [], 0
    for p, length in chains:
        xi = np.clip(np.round(p[:, 0]).astype(int), 0, w - 1)
        yi = np.clip(np.round(p[:, 1]).astype(int), 0, h - 1)
        lf = float(np.percentile(lumi[yi, xi], 60))
        sf = float(np.percentile(sat[yi, xi], 60))
        # 周围底色：在上下左右各 R px 处采样取中位，避开线自身
        ys = [np.clip(yi + dy, 0, h - 1) for dy in (-R, R)]
        xs = [np.clip(xi + dx, 0, w - 1) for dx in (-R, R)]
        bgv = np.concatenate([lumi[y, xi] for y in ys] +
                             [lumi[yi, x] for x in xs])
        bf = float(np.median(bgv))
        is_white_line = (line_l > 0 and lf > line_l) or (sat_max > 0 and sf < sat_max)
        is_dark_bg = (bg_l > 0 and bf < bg_l)
        # 必须"浅(或灰) + 暗底"同时成立；避免误删浅底上的白线(如白发高光)。
        if is_white_line and (bg_l <= 0 or is_dark_bg) and lf > 0.42:
            ndrop += 1
            continue
        keep.append((p, length))
    return keep, ndrop


def drop_off_boundary(chains, boundary, min_frac=LINE_ON_BOUNDARY):
    """删掉"不在色块边界上"的线——材质纹理被误当线稿的根因。

    引擎是「先量化出色块、再提线」，所以真正的轮廓线必然落在色块与色块的交界处。
    如果一条线大部分落在同一色块内部（比如金属拉丝、布料排线、渐变肌理），
    它就不是轮廓，而是纹理；留着会让画面显得脏、糊、满是碎线。
    判据：沿线采样，落在边界带上的点占比 < min_frac 就整条删。
    """
    if boundary is None or not chains or min_frac <= 0:
        return chains, 0
    h, w = boundary.shape[:2]
    keep, ndrop = [], 0
    for p, length in chains:
        xi = np.clip(np.round(p[:, 0]).astype(int), 0, w - 1)
        yi = np.clip(np.round(p[:, 1]).astype(int), 0, h - 1)
        frac = float(boundary[yi, xi].mean())
        if frac < min_frac:
            ndrop += 1
            continue
        keep.append((p, length))
    return keep, ndrop


def colored_line_svg(rgb: np.ndarray, mask: np.ndarray, stroke_width: float,
                     n_groups: int = 24, sat_boost: float = 1.25,
                     min_len: float = 8.0, eps: float = 0.7,
                     boundary=None):
    """按原图实际颜色画 CNN 线稿（不压暗）。

    线稿的颜色取原图该处的色：网袜线在原图是粉色 → 画出来就是粉线；
    轮廓线原图是暗色 → 自然是黑线。用 stroke 走中心线，每条线采样沿线原图色，
    再聚成 n_groups 组，避免每条线一个颜色导致文件爆炸。

    返回 (svg片段, 路径数, 分组数)。
    """
    import linenet_line as ln
    chains = ln.trace_centerlines(ln.thin(mask), min_len=min_len, eps=eps)
    if not chains:
        return "", 0, 0
    # 高光误检线过滤（深色区域白点根因）
    chains, ndrop = drop_highlight_lines(chains, rgb)
    if not chains:
        return "", 0, 0
    # 纹理线过滤（不在色块边界上的线 = 材质纹理，不是轮廓）
    chains, ndrop2 = drop_off_boundary(chains, boundary)
    if not chains:
        return "", 0, 0
    h, w = mask.shape[:2]
    # 取色策略：
    #   max （v7.22.0 旧）：±R 邻域最亮 + 90 分位 + V×1.12。
    #       → 会把本身是暗色的墨线染成近白（44.8% 线色亮度>230），
    #         画到深色块上就成了小白点。
    #   self（新默认）：取线自身的颜色 + 中高分位，不强行提亮。
    #       墨线本身就暗、粉线本身就亮，天然分开，无需邻域 max。
    mode = os.environ.get("LF_LINECOLOR", "self")
    if mode == "max":
        R = 2
        padded = np.pad(rgb, ((R, R), (R, R), (0, 0)), mode="reflect")
        hue_max = np.zeros((h, w, 3), np.uint8)
        for dy in range(-R, R + 1):
            for dx in range(-R, R + 1):
                patch = padded[R + dy:R + dy + h, R + dx:R + dx + w]
                np.maximum(hue_max, patch, out=hue_max)
        sample = hue_max
        q = 90.0
    else:
        sample = rgb
        q = float(os.environ.get("LF_LINE_Q", "60"))
    cols = []
    for p, _ in chains:
        xi = np.clip(np.round(p[:, 0]).astype(int), 0, w - 1)
        yi = np.clip(np.round(p[:, 1]).astype(int), 0, h - 1)
        pix = sample[yi, xi].astype(np.float32)
        cols.append(np.percentile(pix, q, axis=0))
    cols = np.asarray(cols, np.float32)
    hsv = cv2.cvtColor(np.clip(cols, 0, 255).astype(np.uint8).reshape(1, -1, 3),
                       cv2.COLOR_RGB2HSV).reshape(-1, 3).astype(np.float32)
    hsv[:, 1] = np.clip(hsv[:, 1] * sat_boost, 0, 255)
    if mode == "max":
        hsv[:, 2] = np.clip(hsv[:, 2] * 1.12, 0, 255)
    cols = cv2.cvtColor(hsv.astype(np.uint8).reshape(1, -1, 3),
                        cv2.COLOR_HSV2RGB).reshape(-1, 3).astype(np.float32)

    k = int(max(1, min(n_groups, len(chains))))
    if len(chains) > k:
        crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 12, 1.0)
        _, labels, centers = cv2.kmeans(cols, k, None, crit, 2, cv2.KMEANS_PP_CENTERS)
        labels = labels.reshape(-1)
        centers = centers.astype(np.float32)
    else:
        labels = np.arange(len(chains))
        centers = cols

    # 亮的先画、暗的最后压顶层
    order = np.argsort(-centers.max(axis=1))
    segs = []
    for gi in order:
        d = " ".join(ln._poly_d(p, l) for p, l in zip((c[0] for c in chains), labels)
                     if int(l) == int(gi))
        if not d:
            continue
        rr, gg, bb = (int(np.clip(round(v), 0, 255)) for v in centers[gi])
        segs.append('<g fill="none" stroke="#%02x%02x%02x" stroke-width="%.2f" '
                    'stroke-linejoin="round" stroke-linecap="round"><path d="%s"/></g>\n'
                    % (rr, gg, bb, stroke_width, d))
    return "".join(segs), len(chains), len(segs)


# ==================== 补缝层 ====================

def _snap_palette(svg, pal, max_delta=28.0):
    """把 vtracer 重新采样出的近似色吸附回量化色板。

    为什么必须做：vtracer 输出的每个路径会按它自己的平均色写 fill，同一档色板
    在渐变区会被求成几千个差不到 3 的近似色（实测一张 2880×1620 的图：
    4954 种 fill，其中 78% 的两两色差 < 3）。人眼看不出差别，但色块变得"脏"，
    边缘也会因为相邻小块颜色不同而显得毛糙。

    做法：对 svg 里出现的每个 fill 色，找色板里最近的一档替换；色差超过
    max_delta 的保持原样（避免把刻意保留的深色描线也吃掉）。

    返回 (新 svg, 吸附了几个不同的色)。
    """
    if pal is None or len(pal) == 0:
        return svg, 0
    pal = np.asarray(pal, np.float32)
    cache = {}
    def _one(m):
        hx = m.group(1)
        if hx in cache:
            return cache[hx]
        v = np.array([int(hx[1:3], 16), int(hx[3:5], 16), int(hx[5:7], 16)], np.float32)
        d = np.sqrt(((pal - v) ** 2).sum(1))
        i = int(np.argmin(d))
        out = hx
        if d[i] <= max_delta:
            out = "#%02x%02x%02x" % tuple(int(x) for x in np.round(pal[i]).astype(int))
        cache[hx] = out
        return out
    new = re.sub(r'fill="(#[0-9a-fA-F]{6})"', lambda m: 'fill="%s"' % _one(m), svg)
    before = len(set(re.findall(r'fill="(#[0-9a-fA-F]{6})"', svg)))
    after = len(set(re.findall(r'fill="(#[0-9a-fA-F]{6})"', new)))
    return new, before - after


def add_gap_filler(svg, width=GAP_W, skip_light=GAP_SKIP_LIGHT):
    """直接在每个色块 path 上加 stroke=自身颜色，盖住相邻色块间的亚像素白缝。

    v7.22.2 改法（旧的"复制一份空心描边层"会在白底图勾出毛线团乱线，已弃用）：
      - 描边色 = 色块自身颜色，所以不会出现黑边；
      - 描边很细(width)，只把色块向外撑 0.35px 盖住缝，视觉上几乎不变；
      - 近白块(skip_light)跳过——白块之间漏的是白缝、本来看不出，描了反而勾乱线。
    返回 (新 svg, 描边块数)。
    """
    if width <= 0:
        return svg, 0
    n = [0]

    def _stroke(m):
        tag = m.group(0)
        fm = _FILL_HEX.search(tag)
        if not fm or "stroke=" in tag:
            return tag
        hx = fm.group(1)
        r, g, b = int(hx[1:3], 16), int(hx[3:5], 16), int(hx[5:7], 16)
        lum = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0
        if lum > skip_light:
            return tag
        n[0] += 1
        return (tag[:-2] + ' stroke="%s" stroke-width="%.2f" '
                'stroke-linejoin="round"/>' % (hx, width))

    out = re.sub(r'<path\b[^>]*?/>', _stroke, svg)
    return out, n[0]


# ==================== 实心线带层（v7.26.0，v7.27.0 加固） ====================

def _line_endpoints(mask):
    """找一根线的断头：周围 8 格里只剩 1 个像素是线，就是断头。"""
    u = mask.astype(np.uint8)
    n = cv2.filter2D(u, -1, np.ones((3, 3), np.uint8),
                     borderType=cv2.BORDER_CONSTANT) - u
    return mask & (n == 1)


def _line_outward(mask, ey, ex, steps=6):
    """沿断头往回走几步，算出这根线「本来要往哪边继续」。"""
    h, w = mask.shape
    cur, prev, path = (ey, ex), None, [(ey, ex)]
    for _ in range(steps):
        cy, cx = cur
        nxt = None
        for dy in (-1, 0, 1):
            ny = cy + dy
            if ny < 0 or ny >= h:
                continue
            for dx in (-1, 0, 1):
                if dy == 0 and dx == 0:
                    continue
                nx = cx + dx
                if 0 <= nx < w and mask[ny, nx] and (ny, nx) != prev:
                    nxt = (ny, nx)
                    break
            if nxt is not None:
                break
        if nxt is None:
            break
        prev, cur = cur, nxt
        path.append(cur)
    if len(path) < 3:
        return None
    ty, tx = path[-1]
    vy, vx = float(ey - ty), float(ex - tx)
    nrm = math.hypot(vy, vx)
    return (vy / nrm, vx / nrm) if nrm > 1e-4 else None


def bridge_line_breaks(line, heat, max_gap=BRIDGE_GAP):
    """把断开的线沿原来的走向接上；只有中间确实有线痕迹时才接。

    不会乱连：① 方向必须基本一致；② 中间要有微弱的线信号；
    ③ 中间若有横穿的另一根线就放弃。返回 (新线, 接了几处)。
    """
    if max_gap <= 0:
        return line, 0
    h, w = line.shape
    ep = _line_endpoints(line)
    ys, xs = np.where(ep)
    tang = {}
    for y, x in zip(ys.tolist(), xs.tolist()):
        t = _line_outward(line, y, x)
        if t is not None:
            tang[(y, x)] = t
    if not tang:
        return line, 0
    out = line.copy()
    used = set()
    n = 0
    pys, pxs = np.where(line)
    for (ey, ex), (uy, ux) in tang.items():
        y0, y1 = max(0, ey - max_gap - 1), min(h, ey + max_gap + 2)
        x0, x1 = max(0, ex - max_gap - 1), min(w, ex + max_gap + 2)
        best, best_sc = None, 1e9
        for qy, qx in zip(pys.tolist(), pxs.tolist()):
            if not (y0 <= qy < y1 and x0 <= qx < x1) or (qy, qx) == (ey, ex):
                continue
            dy, dx = float(qy - ey), float(qx - ex)
            dist = math.hypot(dy, dx)
            if dist < 2.0 or dist > max_gap:
                continue
            cos = (dy * uy + dx * ux) / dist
            if cos < 0.82:
                continue
            if (qy, qx) in tang:
                if tuple(sorted(((ey, ex), (qy, qx)))) in used:
                    continue
                qy_u, qx_u = tang[(qy, qx)]
                if -(uy * qy_u + ux * qx_u) < 0.45:
                    continue
                sc = dist * (1.0 - 0.34 * cos)
            else:
                if cos < 0.90:
                    continue
                sc = dist * (1.20 - 0.30 * cos)
            if sc < best_sc:
                best_sc, best = sc, (qy, qx)
        if best is None:
            continue
        qy, qx = best
        dist = math.hypot(qy - ey, qx - ex)
        ny_perp, nx_perp = -(qy - ey) / dist, (qx - ex) / dist
        steps = max(4, int(math.ceil(dist * 1.5)))
        hv, pts, ok = [], [], True
        for k in range(1, steps):
            t = k / float(steps)
            py = int(round(ey + t * (qy - ey)))
            px = int(round(ex + t * (qx - ex)))
            if not (0 <= py < h and 0 <= px < w):
                ok = False
                break
            v = float(heat[py, px])
            p1y = int(np.clip(round(py + 2.5 * ny_perp), 0, h - 1))
            p1x = int(np.clip(round(px + 2.5 * nx_perp), 0, w - 1))
            p2y = int(np.clip(round(py - 2.5 * ny_perp), 0, h - 1))
            p2x = int(np.clip(round(px - 2.5 * nx_perp), 0, w - 1))
            if v >= 0.40 and heat[p1y, p1x] >= 0.45 and heat[p2y, p2x] >= 0.45:
                ok = False  # 这是横穿的另一根线，不是断口
                break
            hv.append(v)
            pts.append((py, px))
        if not ok or not hv or float(np.mean(hv)) < (0.08 if len(hv) <= 4 else 0.12):
            continue
        prev = (ey, ex)
        for py, px in pts + [(qy, qx)]:
            if abs(py - prev[0]) == 1 and abs(px - prev[1]) == 1:
                out[py, prev[1]] = 1  # 补成横平竖直，避免斜角漏缝
            out[py, px] = 1
            prev = (py, px)
        used.add(tuple(sorted(((ey, ex), (qy, qx)))))
        n += 1
    return out, n


def bridge_diagonal_4conn(mask, guide):
    """把只在角上挨着的色块补成横平竖直相接，保证闭合、不留斜缝。"""
    if not BAND_4CONN:
        return mask
    out = mask.copy()
    d1 = out[:-1, :-1] & out[1:, 1:] & (~out[1:, :-1]) & (~out[:-1, 1:])
    ys, xs = np.where(d1)
    if len(ys):
        pa = guide[ys + 1, xs] >= guide[ys, xs + 1]
        out[ys[pa] + 1, xs[pa]] = True
        out[ys[~pa], xs[~pa] + 1] = True
    d2 = out[1:, :-1] & out[:-1, 1:] & (~out[:-1, :-1]) & (~out[1:, 1:])
    ys, xs = np.where(d2)
    if len(ys):
        pa = guide[ys, xs] >= guide[ys + 1, xs + 1]
        out[ys[pa], xs[pa]] = True
        out[ys[~pa] + 1, xs[~pa] + 1] = True
    return out


def solid_band_svg(rgb, fill, width_px=SOLID_BAND_PX, color=SOLID_BAND_COLOR,
                   progress=None):
    """把 CNN 轮廓线加粗成「有宽度的闭合实心带」，供切片软件当色片打印。

    和老的线稿层区别：
      老：stroke 描边，只有一条细线的宽度 → 打印挤不出料、翘成塑料丝；
      新：先把线变成实心区域再描外轮廓 → 一个闭合 path = 一枚深色色片。

    只保留落在色块交界处的线（真轮廓），色块内部的材质纹理不输出，
    否则金属拉丝、布料排线会变成一堆脏点。提取失败时安静返回空，
    绝不影响主流程（打印版仍能出纯色块）。

    返回 (svg片段, 闭合轮廓数, 覆盖画面百分比, 接上几处断线, 实际用的门槛)。
    """
    if not EMIT_SOLID_BAND or width_px <= 0:
        return "", 0, 0.0, 0, float(BAND_HEAT_MIN)
    try:
        import linenet_line as ln
        heat = ln.heatmap(rgb, progress=progress)
        line = ln.filter_small(ln.steger_lines(heat), MIN_LINE_PX)
        if line is None or not np.any(line):
            return "", 0, 0.0, 0, float(BAND_HEAT_MIN)
        # v7.29.0：按这张图自己的线条清晰度定门槛。
        # 线条清楚的图 → 参照值高 → 门槛顶到 0.40（和 v7.28 一样干净）；
        # 线条淡的图 → 参照值低 → 门槛自动降到 0.22~0.40 之间，轮廓找回来。
        thr = float(BAND_HEAT_MIN)
        if AUTO_BAND_THR:
            try:
                q = float(np.percentile(heat[line], int(AUTO_BAND_Q)))
                thr = float(np.clip(q * float(AUTO_BAND_SCALE),
                                    float(AUTO_BAND_MIN), float(BAND_HEAT_MIN)))
            except Exception:
                thr = float(BAND_HEAT_MIN)
        if progress:
            try:
                progress("轮廓把握门槛：按本图自动定在 %.2f" % thr)
            except Exception:
                pass

        # 色块边界带 = 形态学梯度再向外扩一圈，跟老线稿层用同一套判据。
        k = np.ones((3, 3), np.uint8)
        dil = cv2.dilate(fill, k)
        ero = cv2.erode(fill, k)
        boundary = (np.abs(dil.astype(np.int16) - ero.astype(np.int16)).sum(2) > 0)
        boundary = cv2.dilate(boundary.astype(np.uint8), k).astype(bool)
        line_b = line & boundary
        # 只保留 AI 有把握的强轮廓：背景水印、软阴影上的弱线不勾成深色带。
        # v7.29.0 起这道门槛按图自动调（见上面 thr），不再一刀切。
        if thr > 0:
            line_b &= heat >= thr
        if not np.any(line_b):
            return "", 0, 0.0, 0, thr
        # v7.27.0：先把断开的线沿走向接上，否则打印时一根头发会断成两截。
        line_b, nbridge = bridge_line_breaks(line_b, heat)
        if BRIDGE_GAP and progress:
            try:
                progress("接断线：补上 %d 处断口" % nbridge)
            except Exception:
                pass

        # 加粗成实心带：椭圆结构元膨胀，2px 时正好是"两个像素宽"的一根带。
        bw = max(2, int(round(width_px)))
        ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (bw, bw))
        grown = cv2.dilate(line_b.astype(np.uint8), ker).astype(np.uint8)
        # 线条挤在一起的地方（五官、衣褶）不膨胀，避免深色带连成黑块。
        kk = max(3, int(SOLID_BAND_DENSE_K))
        if kk % 2 == 0:
            kk += 1
        density = cv2.boxFilter(line_b.astype(np.float32), ddepth=-1,
                                ksize=(kk, kk), normalize=False)
        band = np.where(density > float(SOLID_BAND_DENSE),
                        line_b.astype(np.uint8), grown)
        # v7.27.0：斜角相接的色带补成横平竖直，切片软件不会再当成断线。
        band = bridge_diagonal_4conn(band, heat)

        # 每条连通带描成一个闭合 path（颜色统一，打印只需多备一卷深色料）。
        # 【v7.26.0 关键】必须用 RETR_CCOMP 把「带中间的小空洞」也描出来：
        # 眼睛/嘴巴的几根线加粗后会连成一片，只取最外轮廓(RETR_EXTERNAL)
        # 会把中间空隙一起填成黑块，五官直接糊掉。配 fill-rule="evenodd"
        # 后，洞会被正确挖空，只剩细细的深色轮廓。
        cnts, _ = cv2.findContours(band, cv2.RETR_CCOMP,
                                   cv2.CHAIN_APPROX_SIMPLE)
        parts = []
        for c in cnts:
            if cv2.contourArea(c) < 2:
                continue
            pts = c.reshape(-1, 2)
            d = "M" + " L".join("%d %d" % (x, y) for x, y in pts) + " Z"
            parts.append(d)
        if not parts:
            return "", 0, 0.0, nbridge, thr
        seg = ('<g id="solid-line-band" data-role="printable-ink-band" '
               'fill="%s" fill-rule="evenodd">\n<path d="%s"/>\n</g>\n'
               % (color, " ".join(parts)))
        return seg, len(parts), round(float(band.mean()) * 100.0, 2), nbridge, thr
    except Exception:
        # 提线模型缺失/异常时退回纯色块，保证转换一定成功。
        return "", 0, 0.0, 0, float(BAND_HEAT_MIN)


# ==================== 主流程 ====================

def _trace_softbg(work, ow, oh, heat, dst, step, t0):
    """嵌平滑底图模式：原图压成 JPEG 垫底 + 矢量线稿叠在上面。

    用于柔和渐变/徽章类图（线覆盖率低）。这类图用纯色块会出硬边色带，
    底图直接保留原图的连续渐变，硬边消失、文件还小；线稿仍是矢量。
    线稿层与纯矢量模式完全共用同一套 colored_line_svg，保证两种模式观感一致。
    """
    import linenet_line as ln
    h, w = work.shape[:2]

    # 1) 底图：原图直接压 JPEG（soft=0：实测任何模糊都会掉画质，网点图尤甚）
    ok, enc = cv2.imencode(".jpg", cv2.cvtColor(work, cv2.COLOR_RGB2BGR),
                           [cv2.IMWRITE_JPEG_QUALITY, SOFT_BG_JPEG_Q])
    if not ok:
        raise RuntimeError("嵌底图压缩失败")
    b64 = base64.b64encode(enc.tobytes()).decode("ascii")
    image_layer = (
        '<g id="smooth-base-layer" data-role="raster-base">'
        '<image x="0" y="0" width="%d" height="%d" preserveAspectRatio="none" '
        'href="data:image/jpeg;base64,%s"/></g>\n' % (w, h, b64))

    # 2) 线稿层（复用已算的 heat，与纯矢量模式同一套提线/着色逻辑）
    seg, npath, ngroup = "", 0, 0
    try:
        line = ln.filter_small(ln.steger_lines(heat), MIN_LINE_PX)
        if line is not None and np.any(line):
            seg, npath, ngroup = colored_line_svg(
                work, line, stroke_width=LINE_WIDTH, n_groups=LINE_COLOR_GROUPS,
                sat_boost=LINE_SAT_BOOST, min_len=LINE_MIN_LEN, eps=0.7)
    except Exception:
        seg, npath, ngroup = "", 0, 0
    line_layer = ('<g id="line-art-layer" data-role="cnn-line-art-layer">\n%s</g>\n'
                  % seg) if seg else ""

    # 3) 拼装：viewBox=工作网格，显示尺寸=原图（与纯矢量模式一致）
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" version="1.1" '
           'width="%d" height="%d" viewBox="0 0 %d %d" '
           'preserveAspectRatio="xMidYMid meet" data-engine="linefirst-softbg">\n'
           '<title>Line-first smooth-gradient artwork</title>\n'
           '%s%s</svg>\n' % (ow, oh, w, h, image_layer, line_layer))
    with io.open(dst, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(svg)

    return dict(mode="linefirst-softbg", src=dst, dst=dst,
                grid="%d (softbg)" % w, colors=0, paths=seg.count("<path"),
                regions=0, line_paths=npath, line_groups=ngroup,
                boundary_paths=0, gap_paths=0, bands=0,
                bytes=os.path.getsize(dst), hd="",
                engine="softbg", seconds=round(time.time() - t0, 1))


class _SkipPrintCheck(Exception):
    """内部用：大图跳过打印体检。"""


def trace(src: str, dst: str, progress=None, colors: int = 0) -> dict:
    """图片 → SVG。返回统计 dict。"""
    t0 = time.time()

    def step(msg):
        if progress:
            try:
                progress(msg)
            except Exception as _exc:
                # v7.31.0：取消信号必须穿透。原来这里 except Exception: pass
                # 把用户的「停止」也一起吞了——异常进不来，转换就会跑完整张图。
                if type(_exc).__name__ == "ConversionCancelled":
                    raise
                pass

    from PIL import Image as _I

    step("读入图片…")
    rgb = _load_rgb(src)
    oh, ow = rgb.shape[:2]
    # 目标工作宽度：WORK_W>0 用固定值（旧行为），否则跟随原图但不超过 MAX_WORK_W
    _ww = int(WORK_W) if WORK_W and WORK_W > 0 else min(int(ow), int(MAX_WORK_W))
    sc = _ww / float(ow)
    if ow > _ww:
        # 缩小：INTER_AREA 抗锯齿最好（相当于把多个像素平均掉）
        work = cv2.resize(rgb, (_ww, max(1, int(round(oh * sc)))),
                          interpolation=cv2.INTER_AREA)
    elif ow < _ww:
        # 放大：INTER_AREA 在放大时会出块状阶梯，必须换平滑插值
        work = cv2.resize(rgb, (_ww, max(1, int(round(oh * sc)))),
                          interpolation=cv2.INTER_LANCZOS4)
        # v7.27.0：放大后把整体明暗/冷暖锚回原图，只保留放大修出的细节。
        work = anchor_lab_tone(rgb, work)
        step("放大后把颜色锚回原图（防止肤色跑偏）")
    else:
        work = rgb
    h, w = work.shape[:2]

    # ---------- 0) 自动双模式分流（v7.24.0 打印模式默认关闭嵌底图）----------
    # 3D 打印叠色必须全程纯矢量色块：<image> 位图切片软件读不了，打印会丢色，
    # 所以 SOFT_BG_ENABLED=0 时整段跳过，所有图都走下面的纯色块流程。
    # 只有回滚开关设 1（当图片看）时才按线覆盖率分流到嵌底图模式。
    if SOFT_BG_ENABLED:
        try:
            import linenet_line as _ln
            _heat = _ln.heatmap(work)
            _ratio = float((_heat > 0.30).mean()) * 100.0
            if _ratio < SOFT_BG_RATIO:
                step("平滑渐变图（线覆盖 %.2f%%）→ 嵌底图模式…" % _ratio)
                return _trace_softbg(work, ow, oh, _heat, dst, step, t0)
            step("细节丰富图（线覆盖 %.2f%%）→ 纯矢量模式…" % _ratio)
        except Exception:
            pass  # 判据失败一律回退老流程，保证不崩

    # ---------- 1) 色阶量化 + 空间投票 ----------
    # v7.33.0：先按图挑色数（平涂图快、纹理图清楚），判据只采样 640px，零点几秒。
    _bands, _detail, _score, _why = auto_bands(work)
    step("按图选色数：" + _why)
    step("色阶量化（%d 档）…" % _bands)
    fill, n_used, _labels, _pal = posterize(work, progress=step, return_maps=True,
                                           bands=_bands, detail=_detail)
    # v7.28.0：去掉原图噪点留下的针尖小白点（大腿/腹部那种密集小点）。
    fill, n_dewhite = strip_isolated_bright(fill)
    if n_dewhite:
        step("去掉 %d 个针尖小白点" % n_dewhite)
    n_smooth = 0
    if EDGE_SMOOTH:
        fill, n_edge, n_smooth = smooth_color_edges(fill)
        if n_smooth:
            step("色块边界顺滑：处理 %d 个边缘像素" % n_smooth)
    step("已分出 %d 种色阶，正在描摹…" % n_used)

    # ---------- 1.5) 打印体检（v7.25.0 自研）----------
    # 借鉴 Lumina-Vec「打印前检查」思路，但自研实现：直接从色块图统计，
    # 不用无头浏览器渲染，毫秒级。报告跟着 SVG 走（写进 metadata），
    # 同时经返回值透传给 GUI 显示。体检失败绝不影响转换主流程。
    import printcheck as _pc
    try:
        # v7.32.0：打印体检纯粹是「给打印提建议」的报告，不改 SVG 一个字节。
        # 大图上它要跑 60 秒（占总耗时 23%），用户明确说「打印的问题不用管」，
        # 所以超过 PRINTCHECK_SKIP_PX 像素时直接跳过，_report 留空占位。
        if fill.shape[0] * fill.shape[1] > PRINTCHECK_SKIP_PX:
            step("打印体检：大图跳过（不影响 SVG 输出）")
            raise _SkipPrintCheck()
        _report = _pc.check(fill)
    except _SkipPrintCheck:
        _report = dict(level="skipped", colors=n_used, regions=0,
                       tiny_regions=0, thin_area_pct=0.0,
                       verdict="大图跳过（不影响输出）", print_mm=_pc.PRINT_LONG_MM,
                       line_mm=_pc.LINE_MM)
    except Exception:
        _report = dict(level="none", colors=n_used, regions=0,
                       tiny_regions=0, thin_area_pct=0.0,
                       verdict="体检未完成", print_mm=_pc.PRINT_LONG_MM,
                       line_mm=_pc.LINE_MM)
    step("打印体检：" + _report.get("verdict", ""))

    # ---------- 2) vtracer 平滑描摹 ----------
    tmp = tempfile.mkdtemp(prefix="linefirst_")
    png = os.path.join(tmp, "fill.png")
    raw = os.path.join(tmp, "fill.svg")
    try:
        _I.fromarray(fill).save(png, "PNG", compress_level=1)
        # cutout 模式：互不重叠的平铺色块。stacked 叠加模式会让满屏底色盖住细节。
        kw = core._ref_kwargs(core.Settings(mode=core.MODE_REF))
        core._vtrace(png, raw, **kw)
        svg = io.open(raw, encoding="utf-8").read()
    finally:
        for p in (png, raw):
            try:
                if os.path.isfile(p):
                    os.remove(p)
            except OSError:
                pass
        try:
            os.rmdir(tmp)
        except OSError:
            pass

    # 把 vtracer 重新采样的近似色吸附回量化色板（细节见 _snap_palette 注释）
    svg, _nsnap = _snap_palette(svg, _pal)
    if _nsnap > 0:
        step("色板吸附：合并 %d 个近似色" % _nsnap)

    # 根节点重写：viewBox = 工作网格，显示尺寸 = 原图
    _title = "3D-print color layers" if not EMIT_LINE_LAYER else "Line-first flat artwork"
    svg = core._set_root(svg, w, h, ow / float(w), _title)
    _purpose = "3d-print" if not EMIT_LINE_LAYER else "view"
    svg = svg.replace("<svg ", '<svg data-engine="linefirst" data-purpose="%s" ' % _purpose, 1)

    # ---------- 3) 线稿层（3D 打印叠色默认不输出）----------
    # CNN 线稿是 1~2px 彩色细线，打印时要么挤不出、要么翘成塑料丝，费料又破坏
    # 画面，所以 EMIT_LINE_LAYER=0 时整层跳过（还能省掉两次模型推理、明显提速）。
    # 注意：色块分区靠的是 posterize() 里的像素边缘检测，跟这层线稿无关，
    # 关掉它不影响色块结构，只是不再往色块上面叠装饰细线。
    seg, npath, ngroup = "", 0, 0
    if EMIT_LINE_LAYER:
        step("压回线稿（原色，网袜粉线保留）…")
        import linenet_line as ln
        if ln.available():
            heat = ln.heatmap(work, progress=progress)
            line = ln.filter_small(ln.steger_lines(heat), MIN_LINE_PX)
            # 色块边界带：先腐蚀再膨胀，相邻色块间的交界就变成一条窄带。
            # 线稿只保留落在这条带上的（真轮廓），色块内部的纹理线被过滤掉。
            _k = np.ones((3, 3), np.uint8)
            _dil = cv2.dilate(fill, _k)
            _ero = cv2.erode(fill, _k)
            boundary = (np.abs(_dil.astype(np.int16) - _ero.astype(np.int16)).sum(2) > 0)
            boundary = cv2.dilate(boundary.astype(np.uint8), _k).astype(bool)
            try:
                seg, npath, ngroup = colored_line_svg(
                    work, line, stroke_width=LINE_WIDTH, n_groups=LINE_COLOR_GROUPS,
                    sat_boost=LINE_SAT_BOOST, min_len=LINE_MIN_LEN, eps=0.7,
                    boundary=boundary)
            except Exception:
                try:
                    seg, npath = ln.stroke_svg_center(
                        line, stroke_width=LINE_WIDTH, color="#1a1520",
                        min_len=LINE_MIN_LEN, eps=0.7)
                    ngroup = 1
                except Exception:
                    seg, npath, ngroup = "", 0, 0

    # ---------- 3.5) 实心线带（v7.26.0，打印版默认开）----------
    # 老的细线稿层不适合打印；这里把真轮廓加粗成 2px 宽的闭合实心色带，
    # 找回发丝/五官轮廓。提线失败就安静退回纯色块，不影响主流程。
    band_seg, nband, band_cov, nbridge = "", 0, 0.0, 0
    band_thr = float(BAND_HEAT_MIN)
    if EMIT_SOLID_BAND:
        step("把轮廓加粗成实心线带（%d px）…" % SOLID_BAND_PX)
        band_seg, nband, band_cov, nbridge, band_thr = solid_band_svg(
            work, fill, SOLID_BAND_PX, SOLID_BAND_COLOR, progress=progress)
        if band_seg:
            step("实心线带：%d 条色片，覆盖 %.2f%%" % (nband, band_cov))
            # 同步写进体检报告，GUI 右键和 SVG metadata 里都能看到这笔"深色料"。
            _report["band_px"] = SOLID_BAND_PX
            _report["band_paths"] = nband
            _report["band_coverage"] = band_cov
            _report["bridged"] = nbridge
            _report["band_heat_min"] = round(float(band_thr), 2)
            _report["band_auto"] = int(bool(AUTO_BAND_THR))

    # ---------- 4) 补缝 + 拼装 ----------
    step("补缝并拼装…")
    ngap = 0
    svg, ngap = add_gap_filler(svg, GAP_W)
    line_layer = ('<g id="line-art-layer" data-role="cnn-line-art-layer">\n%s</g>\n' % seg) if seg else ""
    cut = svg.rfind("</svg>")
    if cut < 0:
        svg += "</svg>\n"
        cut = svg.rfind("</svg>")
    # 实心带放最上层，才能压住底下的色块、看出轮廓。
    svg = svg[:cut] + line_layer + band_seg + svg[cut:]

    # 体检报告写进 SVG metadata：跟着文件走，重新打开也能看到，CLI/GUI 通用。
    # 放在 <svg> 根标签「内部」靠前的位置——GUI 只需读前 200KB 就能拿到，
    # 放末尾的话大文件（几 MB）读不到，会误判成"没有体检信息"。
    #
    # 【v7.25.1 关键修复】旧代码用 svg.find(">") 找根标签结尾，命中的却是
    # 第一行 <?xml version="1.0" ...?> 里的 >，结果 metadata 被插到了根元素
    # 「外面」。XML 只允许一个根，浏览器/切片软件读到第二个 <svg> 就报
    # "Unexpected token <"，整张图打不开。现在改成从 <svg 开始逐字符扫描，
    # 跳过引号内的 >，准确找到根标签真正的结尾。
    try:
        import re as _re
        import xml.sax.saxutils as _sx
        _meta = ('<metadata id="printcheck" data-level="%s">%s</metadata>\n'
                 % (_report.get("level", "none"),
                    _sx.escape(_pc.report_text(_report))))
        _s = svg.find("<svg")
        if _s >= 0 and len(svg) > _s + 4 and svg[_s + 4] in " \t\r\n>":
            _q, _i = None, _s + 4
            while _i < len(svg):
                _c = svg[_i]
                if _q:
                    if _c == _q:
                        _q = None
                elif _c in "\"'":
                    _q = _c
                elif _c == ">":
                    break
                _i += 1
            if _i < len(svg):
                svg = svg[:_i + 1] + "\n" + _meta + svg[_i + 1:]
    except Exception:
        pass

    # 写盘前自检：宁可丢掉体检报告，也绝不能让用户拿到一张打不开的图。
    # v7.25.0 就是没有这一步，坏文件发到了用户手上才发现。
    try:
        import re as _re2
        import xml.etree.ElementTree as _ET
        try:
            _ET.fromstring(svg)
        except Exception:
            # 解析失败：先摘掉刚加的 metadata 再验一次；能过就少个体检报告，
            # 但图一定能正常打开。
            try:
                svg = _re2.sub(r'<metadata id="printcheck".*?</metadata>\s*',
                               '', svg, flags=_re2.S)
                _ET.fromstring(svg)
            except Exception:
                pass
    except Exception:
        pass

    with io.open(dst, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(svg)

    fills = set(_FILL_HEX.findall(svg))
    return dict(mode="linefirst", src=src, dst=dst,
                grid="%d (linefirst)" % w,
                colors=len(fills), paths=svg.count("<path"),
                regions=n_used, line_paths=npath, line_groups=ngroup,
                boundary_paths=ngap, gap_paths=ngap, bands=n_used,
                band_paths=nband, band_coverage=band_cov, band_px=SOLID_BAND_PX,
                bridged=nbridge, anchor_color=int(bool(ANCHOR_AFTER_UP and ow < _ww)),
                auto_bands=_bands, texture_score=round(float(_score), 4),
                dewhited=n_dewhite, edge_smoothed=n_smooth,
                band_heat_min=round(float(band_thr), 2),
                bytes=os.path.getsize(dst), hd="", printcheck=_report,
                seconds=round(time.time() - t0, 1))


# ==================== 旧实现（v7.21.x 分水岭路线，保留作回退） ====================

def trace_watershed(src: str, dst: str, progress=None, colors: int = 0) -> dict:
    """v7.21.x 的分水岭分区实现。仅用于回退对照，主流程已改用 trace()。

    思路：CNN 线稿当墙 → 灰度局部极小值当种子 → 分水岭长盆地 → 每盆地按明暗分 3 级。
    缺点：渐变区梯度抖动导致碎块，平滑区又切得太粗。
    """
    import linefirst_v7212_backup as old
    return old.trace(src, dst, progress=progress, colors=colors)
