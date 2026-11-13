# Agent Note: 把构建改成「节点 + 目标」的组合，并让产物目录按约定落位

Status: implemented

> 取代：[以单一入口编排全部阶段，并让人工确认与规范验收各守其位](2026-09-10-psd2ui-pipeline-entry.md) — 部分：入口只做编排、清单由阶段报告推导、人工项只认字面量真值、变体运行不评估规范验收，这四条仍然有效；被取代的是「固定六阶段表 + `build <psd> --out <dir>`」这一形状。

## 问题

三端各自的生成器早已可用，`build` 也已经把它们串成一条链。真正的问题出在**串联的方式**：阶段表是一张写死的六步清单（parse → classify → assets → html → ugui → fgui），于是三个具体困难没有任何一种形状能表达。

1. **「只出页面」不是一个可表达的要求。** 表里六步全在，任何一次运行都要跑完三端；想少跑一端只能绕开 `build` 手敲四五个子命令，而那条路径没有清单、没有验收。
2. **FGUI 的语义层在管道之外。** `uiir` 写的是输出根目录的 `uiir.json`，没有自己的 stage 报告，因此 `manifest.aggregate()` 看不见它；需要它时是 fgui 阶段**内联调用**它（`commands/fgui.py` 的 auto 分支），`batch` 又用 `--with-uiir` 再走一遍。一份文档因此可能被解析三次，且 `uiir` 的 `manifest.json` 与聚合清单抢同一个文件名。
3. **目标的位置只能靠参数。** `--out`、`--dist`、`--project` 全部必填，而实际上每个项目的约定是清楚的：中间产物一份一目录、三端各有自己的落点。参数化让「一条命令出产物」变成「先查文档再拼命令行」。

还有一个反向的约束：这些问题的每一条都容易被顺手扩大成功能改动（比如「统一 parse 节点」）。而三端消费的解析产物与 `ir` 节点的语义产物信息互补、隐藏层策略相反、身份方案相反，合并会让三端产物同时漂移，并丢掉 legacy 侧独有的状态页与槽位能力。所以需要的不是「换一个更大的阶段」，而是**让编排本身可组合**。

## 决策

### 节点回答一个问题，目标决定用哪些节点

`pipeline.NODES` 是一张节点表，每个节点声明自己的产物目录（`stage`）、依赖（`requires`）和可选的条件（`gate`）：

| 节点 | 产物 | 依赖 |
| --- | --- | --- |
| `parse` | `01-parse/` | 源 PSD |
| `classify` | `02-classify/` | `parse` |
| `assets` | `03-assets/` | `parse`、`classify` |
| `ir` | 输出根的 `uiir.json`、`diagnostics.json` | `parse`、`classify` |
| `html` | `04-html/` + 页面目录 | `parse`、`classify`、`assets` |
| `ugui` | `05-ugui/` + Unity 工程 | 同上 |
| `fgui` | `06-fgui/` + FairyGUI 工程 | 同上（IR 引擎还要求 `ir`） |

`TARGETS` 把每个交付物写成它需要的节点链。`pipeline.resolve(targets)` 取所选目标节点的**并集**并按 `ORDER` 排序，因此共享节点只跑一次；`pipeline.run()` 顺序驱动它们。这不是「多一张表」：`resolve` 是唯一的编排实现，单节点的调试子命令与三端构建走的是同一个函数。

依赖不被信任而是被检查：`resolve` 会拒绝对某个目标的选择，如果它需要的节点没有被任何被选中的目标提供——管道不得因为调用方没说而悄悄长大。

### `ir` 是一个带条件的节点

`ir` 的 gate 就是原先 fgui 阶段里那团判断：只有 FGUI 目标、且引擎为 `ir`（或 `auto` 遇上声明了 `#screen`/`#lib` 的文档）时才进入管道。被 gate 掉的节点在运行结果里记为 `skipped`，**从不记为 `ok`**——「没需要」和「跑了并通过」必须是两件可区分的事。

这条同时删掉了两处绕行：fgui 阶段不再内联调用 `run_uiir`，`batch` 不再有 `--with-uiir`（`--fgui-engine ir` 本身就是「需要语义层」的完整说法）。

### 产物按目标落位，聚合清单按目录、验收报告按运行

中间产物 `artifacts/<文档名>/`、页面 `html/<文档名>/`、Unity 工程 `unityproject/`、FairyGUI 工程 `fguiproject/`，全部是约定默认值；`--out`/`--html-dist`/`--unity-project`/`--fgui-project` 仍在，但规范运行不需要它们。

聚合清单不再假定三端的阶段报告都在：产物清单与入口清单只描述**这个目录里实际持有的目标**（由各端 stage report 判定），与 `manifest.aggregate()` 扫描 stage 报告的范围一致。这条范围是刻意统一的——先做过一版「按本次运行的目标」的清单，结果是往同一个目录先后跑两个目标时，`stages` 列出五项而 `outputs` 只列一项（实测），两个键在描述不同的东西。

验收报告是另一回事，它只描述**本次运行检查了什么**：只为已产出的目标保留条目，另外几端的条目**不出现**——记 `pending` 会被读成「还没判定」，记 `passed` 更是伪造。

### 变体运行与语义层互斥

`--variant` 在 parse 节点内部施加，而语义层是**第二遍**独立的文档遍历，不接受变换。原先这条矛盾被埋在 fgui 阶段的自动分支里不可见：IR 描述的是未变换的文档，其余产物描述的是变体，而 FairyGUI 产物由前者生成。现在 `ir` 节点在 `variant` 非空时直接拒绝并给出去路（用 `--engine legacy` 或去掉 `--variant`），而不是产出那种混合体。

### 失败要同时说出节点和目录

`NodeFailure` 的消息形如 `node parse (01-parse) failed (exit code 1)`。节点名是调用方在命令行里用的词，目录名是他在磁盘上找得到的词，两者都要有。

## 曾考虑的替代方案

### 为什么不把 parse 统一成一个节点？

那是最初的设想，也是被数据否掉的一条。三端消费的 `01-parse` 与 `ir` 节点的 `uiir.json` 不是「同一件事的两种写法」：前者产出样式参数（`colors.json`、`features.json` 是 html/ugui 的输入），后者的节点记录只有 `bbox`/`children`/`kind`/`package`/`uid`/`visible`；两者的隐藏层策略相反（`parse.reader` 整棵丢弃隐藏层，`uiir` 必须保留——`@down` 状态图本身就是隐藏层内容）；身份方案也相反（遍历序 id 对 `layer_id`/路径哈希）。合并到任一侧都会让三端产物同时漂移，并丢掉另一侧独有的能力。

所以这一轮只做编排层：**保留两个前端、三个后端，让它们的组合可表达**。真正的「一个 parse」要等 `fgui_ir` 补齐状态页、槽位、list/loader 之后才谈得上，那是一件功能工作，不是这次的结构工作。

### 为什么不给每个阶段加一个 `--only` 之类的开关？

开关把「跑哪些阶段」变成 `build` 的一个参数，看起来更小，但它没有回答「这次运行产出的是哪几端的产物」这个问题：清单、验收、`entries` 仍然要自己猜。目标选择把这件事变成运行的一等输入，下游因此可以直接读它。

### 为什么 `build` 的 CLI 直接换掉，而不是新旧并存？

旧形状（`build <psd> --out <dir>`）与新形状（`build [target…] --src <psd>`）在位置参数上冲突，共存只能靠「有没有 `--src`」来分派——那是把一个暂时兼容变成永久的二义性。调用方只有本仓库的脚本、测试与文档，一次改完比留一个分派器便宜。

## 后果

代价：

- `pipeline.py` 的编排层从「一张 6 行的表」变成一个带依赖校验、条件节点与目标展开的小模块，读的人要多理解两个概念（node / target）。
- 词表变多：`STAGES`/`StageFailure`/`BuildRequest` 被 `NODES`/`ORDER`/`TARGETS`/`NodeFailure`/`Context` 取代，任何外部脚本引用旧名都会断。
- 验收条目与目标的对应关系写进了 `verify/report.py` 的 `Item.requires`，新增目标时要同时想清楚它带哪些条目。

收益：

- 「只出页面」是一条命令：`psd2ui build html --src x.psd`，且清单与验收如实描述这一次。
- 语义层回到管道内：一次运行至多解析一次，`uiir` 不再和聚合清单抢 `manifest.json`，不需要 `--with-uiir`。
- 规范运行不再需要记参数：`psd2ui build --src psd/demo.psd` 就够了。
- 新增一个目标 = 加一个节点 + 一行 `TARGETS`，不必碰编排。

## 验证

- **等价性**：`psd2ui build --src psd/demo.psd` 之外，只出 html 的一次运行中 `01-parse`、`02-classify`、`03-assets`、`04-html` 与 `html/demo` 与已提交产物 `diff -r` 无输出（手工执行，候选提交 `b6b7082`）。
- **组合**：`pipeline.resolve(("html",))` 返回 `parse, classify, assets, html`；`resolve(("html","ugui","fgui"))` 返回全部七个节点且共享节点只出现一次。
- **条件节点**：样例文档不声明包，运行结果里 `ir` 为 `skipped` 且输出目录没有 `ir/`。
- **回归**：全量 `pytest -q` 的失败集合与基线提交 `1a461d8` 完全一致（差异只是环境：缺失的 PSD、被替换的 `fguiproject/assets/demo`），没有新增失败。

## 未覆盖

- 「一个 parse 节点」本身没有做，理由见替代方案一节；`fgui_ir` 的状态页/槽位/list 能力补齐仍然开着。
- 目标选择目前是「全跑或选子集」，没有「跳过某一段但保留其余顺序」的表达；出现了真实需要再说。
- `ir` 节点没有 `<NN>-` 编号目录，它的 `uiir.json`/`diagnostics.json` 因此不出现在聚合清单的 `artifacts`（哈希清单）里。语义层是否需要进入哈希口径是另一个问题，这一轮没有动它。
- `.mozi/` 下的历史过程产物仍提到旧命令形状，它们不随本记录维护。
