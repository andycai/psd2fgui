# 整屏真值验证实验（demo 界面）

判据：`.mozi/artifacts/2026-10-27-screen-truth-criteria.md`
记录：`docs/mozi/agent-notes/implemented/architecture/2026-10-27-fgui-zero-naming-screen-truth.md`
产物：`.mozi/artifacts/2026-10-27-screen-truth/`（原始输出的存档，删了可重建的逐层 PNG，见其 `README.md`）

> 本文件是**实验记录**，命令可重跑，数字都是 `实测`。全部环境：macOS arm64，本机无
> Photoshop，psd-tools **1.19.0**（`pyproject/uv.lock` 锁定，`--screen demo=psd_tools` 的报告
> 会把版本写进 `candidate.renderer_version`），Pillow 12.3、numpy 2.5、Chrome（Playwright
> `channel: chrome`）。

## 复跑方式

```bash
# 一条命令：按设计分辨率截 HTML 产物，与 PSD 自带合并图比
bash pyproject/scripts/screen_truth.sh html/demo psd/demo.psd demo /tmp/truth 16

# 换成「另一个渲染器」当候选（psd-tools 重画整屏）
uv run --project pyproject psd2ui uiir psd/demo.psd --project-root . \
  --out /tmp/truth-pt --screen demo=psd_tools
```

## 真值来自哪里（c1、c2）

```text
psd/demo.psd  has_preview() = True
topil()       -> PIL 750x1334 RGB（Photoshop 存盘时写下的合并图）
composite(ignore_preview=True) -> 另一张图
```

两张图逐像素比较（`实测`）：

| 口径 | 差异 |
| --- | --- |
| 任意字节不同 | 30.5% |
| 单通道差 > 32 | 3.8% |
| 单通道差 > 64 | 2.8% |

结论：`composite()` 不能替身真值。`--render` 写出 `render/reference.png`，只做界面比对的一轮
写出 `screen/reference.png`（sha 相同 `c40e7454…`），像素与 `topil()` 逐字节相等
（`test_the_reference_is_the_merged_picture_photoshop_stored`）。带透明度的文档上，写出的文件
是 `topil()` 合成到白底后的 RGB——即报告实际比较的像素，`mode` 记 `RGB`、`source_mode` 记源图
的模式（`test_an_image_with_transparency_is_exported_flattened`）。

没有合并预览的文件：`has_preview()` 置假后 `reference` 为 `null`、不写图，并删掉同一目录里
上一轮遗留的那张（`test_a_previous_reference_in_the_same_directory_is_removed`）；CLI 同时往
stderr 打一行提示，否则 CI 日志读起来像一轮干净的构建。

## 实验一：HTML 产物 vs 合并图（c6）

候选：`html/demo` 在 750×1334 视口、`deviceScaleFactor=1` 下对 `[data-stage]` 截图，
`sha 4d51c233…`。真值：同一 PSD 的合并图。

整屏差异：**7.45%**（74553/1000500 px，阈值 >16；均值 8.25，最大 255）。
阈值曲线：`0: 23.2% / 4: 8.2% / 8: 7.9% / 16: 7.5% / 32: 6.8% / 64: 5.0%`。

差异承载者前列：

| 差异像素 | 占分到的像素 | 占该层框 | 图层 | 样式 |
| --- | --- | --- | --- | --- |
| 17977 | 82.4% | 82.4% | Scroll View Title | Stroke |
| 9933 | 79.9% | 79.9% | Gradient.tmptxt | GradientOverlay |
| 6686 | 45.4% | 45.4% | InnerGlow.tmptxt | InnerGlow |
| 6174 | 80.0% | 80.0% | Bevel.tmptxt | BevelEmboss |
| 5489 | 1.1% | 0.55% | BgColor.fillcolor | — |
| 2970 | 29.0% | 29.0% | Outline | Stroke |
| 2831 | 40.2% | 40.2% | Glow.tmptxt | OuterGlow |
| 2684 | 62.9% | 62.9% | TMPButton | GradientOverlay |

两个百分比分别是报告里的 `ratio`（差异 / 该层分到的像素）与 `ratio_area`（差异 / 该层自己的
框面积）。二者只在被更小盒子覆盖的层上不同——全屏背景只分到约一半画布，所以 1.1% 与 0.55%
是同一个分子的两个分母。

前 8 位里 7 位带样式：1 `Scroll View Title`(Stroke)、2 `Gradient.tmptxt`(GradientOverlay)、
3 `InnerGlow.tmptxt`(InnerGlow)、4 `Bevel.tmptxt`(BevelEmboss)、6 `Outline`(Stroke)、
7 `Glow.tmptxt`(OuterGlow)、8 `TMPButton`(GradientOverlay)；第 5 位是唯一不带样式的全屏背景层，
它的 `ratio_area` 只有 0.55%——「最小盒子归属」把差异推到了真正的承载者，而不是被背景吃掉。

等面积并列（组与唯一子层同框）是 demo 里的常态：**6 对**节点共享同一个 bbox（`实测`，
枚举 `uiir.json` 里全部 bbox）——`ButtonBule`/`BlueBt.btn`、`VbarBG.sliced`/`Common`、
`ref ButtonBule`/`RefBlueBt.btn`、`Input.bg`/`InputField.ipt`、`ButtonBlack`/`BlackBt.tmpbtn`、
`list.bg`/`DropdownListView.sv`。第一版只按面积排序，等面积时组先到、子层 `assigned=0`，
报告会点名一个 `kind=group`、`effects` 为空的容器。改成按 `(面积, -层嵌套深度, uid)` 决胜后，
子层拿回自己的框（`ButtonBule` 9231 px），组落到 `assigned=0`——它确实不画像素。这 6 对都没有
样式，所以整屏百分比不变；但缺陷与数字无关：子层带样式时，样式线索会整个藏进容器。

**这份排名能在多大程度上说清「哪块效果丢了」**（`实测`，逐条看图核对）：

- `Glow.tmptxt`：产物**画了**外发光，但半径过大——同一行上，合并图的发光到 x≈+63 结束，
  产物一直延伸到图层框边缘（x≈+147，即整框被染色）。所以这一条的正确定性是「发光参数错」，
  不是「发光丢了」。排名把它指出来是对的，性质要读差异图才知道。
- `Gradient.tmptxt` / `TMPButton`：两边的渐变方向一致（下橙上绿），但停靠点与饱和不同，
  产物在字面中部就转绿、底部更红；`Gradient` 框内 79.9% 像素超差，属「有渐变但不对」。
- `Bevel.tmptxt`：产物**有**一个 bevel filter，但颜色完全不同——合并图是暖棕立体字，
  产物是近乎白色的空心立体字（`visual` 核对，同一裁切并排看图）。这里也是「有但错」，
  与 `Glow` 同类。
- `InnerGlow.tmptxt`：产物画了内发光，但强度明显更弱、字面更淡（并排看图区分）。
- `Scroll View Title`：合并图里这行字是半透明浅色、几乎看不出描边；产物是黑色字 + 明显描边。
  这里是**两个方向都错**（字色与描边），单个百分数不区分。
- 无样式的 `Label.iptlb`（75.9%）、`ToggleBg.bg`（61.5%）、`Placeholder.tips`（46.3%）：
  产物把输入框改成了浮动标签 + 占位符结构，文字位置与 PSD 不同。这是产物有意改变交互外观，
  不是渲染丢失——排名同样只给线索。

结论：**排名能指出「哪里差、那块挂了哪些样式」，不能单独断言「某个样式丢了」**。要下这个
结论必须看差异图或做逐层实测（后者正是需要渲染器的那一层）。这条限制写进了模块文档与 Agent
Note，不靠使用者自觉。

两张图看这条限制：`Glow.tmptxt` 的合并图与产物并排，产物把整框染色（发光半径过大）；
`Bevel.tmptxt` 的产物有 bevel filter 但颜色是近白，合并图是暖棕。**「差多少」量得出，
「为什么差」要人看图或做逐层实测。**

## 实验二：正确答案对照（c6 的第二半）

候选：`composite(ignore_preview=True)`（`psd_tools`）。已知答案：五类样式它完全不画
（§1.3 实测：DropShadow / InnerShadow / OuterGlow / InnerGlow / BevelEmboss——demo 里带这
五类样式的层正好 5 个）。

整屏差异：**4.75%**（47561/1000500 px，阈值 >16；均值 3.92，最大 191）。

| 差异像素 | 占分到的像素 | 占该层框 | 图层 | 样式 |
| --- | --- | --- | --- | --- |
| 10408 | 47.7% | 47.7% | Scroll View Title | Stroke |
| 8542 | 68.7% | 68.7% | Gradient.tmptxt | GradientOverlay |
| 8278 | 56.2% | 56.2% | InnerGlow.tmptxt | InnerGlow |
| 2653 | 0.55% | 0.27% | BgColor.fillcolor | — |
| 2407 | 23.5% | 23.5% | Outline | Stroke |
| 2284 | 1.9% | 1.5% | Panel.bg | — |
| 2158 | 28.0% | 28.0% | Bevel.tmptxt | BevelEmboss |
| 2117 | 30.1% | 30.1% | Glow.tmptxt | OuterGlow |

带样式的层占前八位中的六位；**五个「带不绘制样式」的层全部进入承载者名单**（排名 3、7、8、
10、11），合计 15714 px，占全部差异的 33.0%。这才是「答案核对」能支撑的结论，**不是**「热点落在
它们身上」：另外 67% 来自 psd-tools 会画但画得不一样的 Stroke 与 GradientOverlay（参数与色标不同），
而排名第 1、2 正是这两类。所以答案核对的强度是「召回 5/5」，不是「排名就是诊断」。

## 守恒与确定性（c3、c5）

- 像素守恒（`实测`，两次运行都成立）：
  `sum(regions[].assigned) == totals.covered`，
  `sum(regions[].differing) + totals.unattributed == totals.differing`，
  `unattributed = 0`（demo 的画布被图层框铺满）。
- 确定性（`实测`）：同一调用两次写盘，`screen/reference.png`、`screen/demo.json`、
  `screen/demo-diff.png` 三份逐字节相同（`test_two_cli_runs_produce_identical_reference_and_report`）。
- 归属的正确性不靠这两条守恒式：它们与 `assigned`/`differing` 同源，把归属改坏也照样成立
  （`实测`，变异验证）。有效的是与独立实现逐行复算的对拍（见下节）。

## 归属的三处边界（c3 后半）

- **等面积并列**：demo 里恰好有 6 对节点共享同一个 bbox（`实测`，枚举全部 bbox）：
  `ButtonBule`/`BlueBt.btn`、`VbarBG.sliced`/`Common`、`ref ButtonBule`/`RefBlueBt.btn`、
  `Input.bg`/`InputField.ipt`、`ButtonBlack`/`BlackBt.tmpbtn`、`list.bg`/`DropdownListView.sv`。
  只按面积排序时组先到、子层 `assigned=0`，报告点名一个 `kind=group`、`effects` 为空的容器，
  把样式线索藏起来。现在按 `(面积, -层嵌套深度, uid)` 决胜，
  `test_a_group_and_its_only_child_are_not_ties_the_group_wins` 与一条真实 demo 节点对钉住。
- **隐藏祖先**：PSD 的可见性存在两层，隐藏组里的子层自己仍 `visible=True`。状态层（`@down`）
  正是这种结构，所以只查自身标志会把这些层算进归属。`_hidden_subtrees` 沿父链下传标志。
- **别的界面的层**：多界面文档里邻界面越界伸进本裁剪框时，它的盒子本来会赢下那块面积。
  `screen_regions` 按 `node.screen` 过滤。demo 是单界面，这条只有 fake-document 单测覆盖，
  真实多界面语料仍缺（本机没有画板 PSD）。

## 反例与边界（c4）

- 尺寸不符的候选：`uiir ... --screen demo=small.png`（100×100）退出 1，消息含两侧尺寸，
  不做缩放比对；**在渲染之前**判定，因此输出目录不会被写成半成品。
- 候选不存在：退出 2（与「界面名不存在」同类，都是用户给的输入不对），同样在渲染前判定。
- `--screen demo`（缺 `=`）与重复给出同一界面：退出 2。
- 未知界面名 `nope=psd_tools`：退出 2，消息列出本文件所有界面名。
- `--check` 与 `--screen` 同用：退出 2（`--check` 承诺不写盘）。
- `--screen-threshold 32` 不给 `--screen`：退出 2（被静默忽略的开关等于没有）。
- 阈值严格大于：单通道差恰为 16 不计，17 计入（`实测`）。
- 陈旧产物：同一目录先跑有预览的文档、再跑无预览的，`render/reference.png` 会被删掉而不是
  留成上一份的真值；**任何会写盘的轮次**都先清 `screen/`（包括只跑 `--render` 的那一轮，它会
  删掉旧报告引用的真值图），上一轮留下的 `ghost.json` 不再存在。
- `--screen` 单独使用不写逐层图，真值写到 `screen/reference.png`，`render/` 整个不出现；
  同一目录里已有的 `render/`（来自上一次 `--render`）原样保留，不再出现「本轮的
  `reference.png` + 上一份文档的 `render.json`」这种混轮目录。
- 重跑时 `screen/` 整个重建：上一轮留下的报告不会以「本轮证据」的样子留在目录里。
- 位深与模式：`I;16`、`CMYK`、`F` 被拒（退出 2，消息说明要 8 位 sRGB）。16 位 **RGB** PNG 也
  被拒——它 `Image.mode` 都报 `RGB`，只有解码器 rawmode（`RGB;16B`）能看出来，所以这项检查在
  `load()` 之前做（`load()` 会清空 `tile`）。否则一张 16 位截图会被截断后报「整屏差异 99%」。
- 截断的 PNG（IHDR 合法、IDAT 损坏）：在校验阶段就 `load()`，退出 2 且输出目录不存在，
  不会出现「真值已写、报告没写」的半成品。
- 坏 PNG、候选不存在、界面名不可用作文件名、缺 `=`、重复界面名：全部退出 2 且**输出目录不存在**；
  尺寸不符与无合并预览：退出 1 且同样什么都不写。

## 归属的正确性靠独立复算，不靠守恒式

`totals.covered` 与 `totals.unattributed` 就是从同一张标签图算出来的，所以「`sum(assigned)`
等于 `covered`」在任何归属结果下都成立：把归属改成「一个像素都不归」也照样通过（`实测`，
变异验证）。真正能失败的是与一份独立实现对照：

- `test_a_pixel_lands_in_the_same_region_as_an_independent_recount`：用「每区域一张布尔掩码、
  按优先级先到先得」的暴力实现逐像素重建，再逐行比对 `assigned`/`differing`/`max_delta`；
  把 `_attribution` 的写入条件改坏后它会红（`实测`）。
- 守恒式保留为回归护栏，但报告里不再把它当正确性证据。

两个写在这里的前提，免得下次把它读成「与任何实现都对得上」：

1. oracle 复用了 `Region.priority`（`sorted(key=lambda item: item.priority)`），所以它独立于
   归属的写入逻辑，但**不独立于优先级定义**；改坏 `priority`（比如删掉 `-depth`）oracle 不会红，
   那一条由 `test_a_group_and_its_only_child_are_not_ties_the_group_wins` 单独钉住。
2. oracle 与实现共用同一套 alpha 合成约定（`_flatten`）。换成 `convert("RGB")` 做对照时，
   阈值边界上会差几个像素（`实测`：3 行差 1–11 px，因为 PIL 的舍入与
   `alpha_composite` 不同）。这不是缺陷——报告内部 `compare` 与 `diff_map` 用的是同一个函数——
   但「与独立实现一致」这句话只在这套约定下成立。

## 测试计数

```bash
cd pyproject && uv run pytest tests/uiir -q     # 189 passed, 4 skipped（4 skip 因 psd2fgui 的 test.psd 未入库）
cd .. && uv run --project pyproject pytest -q   # 全仓既有红与本次改动前一致
```

知识层不再有 `docs/mozi/scripts/check.py`（上游 v6 移除，main 已删）；本切片不再引用它。
