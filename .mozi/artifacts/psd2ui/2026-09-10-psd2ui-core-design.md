---
artifact_type: design
feature_id: psd2ui-core
version: 3
status: approved
approved_at: 2026-09-10T17:26:34+08:00
frd: .mozi/work/artifacts/psd2ui/2026-09-10-psd2ui-core-frd.md
frd_version: 1
depends_on: []
allowed_paths:
  - pyproject.toml
  - uv.lock
  - .gitignore
  - src/psd2ui/__init__.py
  - src/psd2ui/cli.py
  - src/psd2ui/commands/
  - src/psd2ui/ir/
  - src/psd2ui/parse/
  - src/psd2ui/manifest.py
  - src/psd2ui/variants.py
  - tests/__init__.py
  - tests/parse/
  - tests/variants/
  - scripts/check_determinism.py
  - artifacts/demo/01-parse/
  - artifacts/demo/manifest.json
  - artifacts/demo/run.json
verification:
  - uv run pytest tests/parse tests/variants -q
  - uv run psd2ui parse psd/demo.psd --out artifacts/demo
  - python3 scripts/check_determinism.py artifacts/demo
---

# 设计：PSD 解析内核与工程基线

## 上游引用

- 关联 FRD：`.mozi/work/artifacts/psd2ui/2026-09-10-psd2ui-core-frd.md`（版本 1，已批准）
- 切片标识：`psd2ui-core`（基础切片，无前置依赖）

## 架构决策

### D-1 单一解析内核，产出模式无关 IR

解析层只回答「PSD 里有什么」，不回答「这是什么组件」。所有判定性信息（组件类型、置信度）一律不进入解析产物，由分类器在 IR 之上产生。这样两种分类模式共享同一份解析实现与同一份落盘证据，避免解析逻辑随模式分叉。

被否决的替代做法：让解析层直接输出组件树（少一次转换），但会导致解析实现内嵌判定假设，自动模式无从替换判定规则，且黄金判据失去可检验的中间层。

### D-2 确定性优先：产物按内容寻址，运行遥测分离

FRD 的 REQ-7 要求 run 元数据记录各阶段耗时，而 AC-2 要求两次运行产物逐字节相同——**两者直接冲突**：耗时与运行标识天然逐次变化。

决策：把「产物」与「运行遥测」拆成两个文件，并明确各自的确定性契约：

| 文件 | 内容 | 确定性要求 |
|---|---|---|
| `manifest.json` | 输入内容哈希、工具版本、产物清单、缺失字体清单、降级节点清单 | **必须逐字节确定** |
| `run.json` | run 标识、时间戳、各阶段耗时 | **允许逐次变化**，不参与确定性比对 |

「解析产物」在验收语境下指 `01-parse/` 下五类数据文件与 `manifest.json`；`run.json` 是遥测记录而非产物。该拆分同时被 assets、html、ugui、fgui、acceptance 五个切片沿用，是本项目贯穿性约定。

被否决的替代做法：把所有字段塞进单一 manifest，然后在确定性检查中排除耗时字段。落选原因是「部分排除」会让确定性检查变成一份特例清单，任何一个新增的易变字段都会静默破坏 AC-2。

### D-3 确定性输出的具体手段

- 序列化统一为：键名排序、固定缩进、UTF-8 不转义、文件末尾保留换行。
- 浮点数一律四舍五入到 4 位小数后输出，消除平台浮点尾差。
- 数组顺序一律按稳定的遍历顺序（深度优先、文档序）生成，禁止使用集合迭代顺序。
- 节点标识由确定性遍历分配，不使用内存地址或随机数。
- `manifest.json` 中不出现绝对路径、时间戳、run 标识与耗时。

被否决的替代做法：先输出再排序归一化。落选原因是归一化只能处理已知的抖动来源，无法防御实现中新增的顺序依赖。

### D-4 进阶 PSD 特性：降级光栅化而非中止

样本 PSD 中蒙版、剪贴蒙版、智能对象、调整层均为 0，无法验证其完整语义实现。对这些特性采取：检测到即对该子树调用合成接口光栅化为位图节点，并在 `manifest.json` 的降级清单中记录节点与原因。

被否决的替代做法：完整实现蒙版合成与调整层重放。落选原因是没有任何样本可证伪，属于为不可验证分支编写大量规则；且视觉结果已由合成接口保证正确，代价仅是该子树失去组件语义，而这一点被显式留痕。

**注意**：合成接口依赖解析库的合成扩展（缺该扩展时渐变填充会抛错），因此该扩展是硬依赖而非可选依赖。

### D-5 变体夹具作用于 IR，不回写 PSD

FRD 的 AC-10 要求变体构造过程不修改原始 PSD。解析库不具备可靠的 PSD 写能力，且架构已规定分类器只读 IR，因此在 IR 层施加变换**在语义上精确等价**于改变 PSD 中的图层名。

被否决的替代做法：用图像库回写 PSD。落选原因是既不可靠又无必要——IR 级改名正是「分类是否依赖命名」这一问题的精确实验条件。

### D-6 命令注册与清单聚合的所有权（修订）

本决策消除切片间对同一文件的可写争用，使无依赖切片可以真正并行。起因是规划期的路径冲突扫描发现：七份设计原本都声明 `src/psd2ui/cli.py` 为可写路径（每个切片都要注册自己的子命令），`classify` 与 `assets` 还都写 `manifest.json`——这三处争用会让并行 worktree 的集成必然冲突。

**命令注册插件化**：`src/psd2ui/cli.py` 只作为框架存在，负责构造顶层参数解析器并**发现并加载** `src/psd2ui/commands/` 下的命令模块，对每个模块调用其 `register(subparsers)` 函数。框架本身**不含任何具体子命令**。各切片只新增属于自己的一个命令模块：

| 切片 | 命令模块 | 子命令 |
|---|---|---|
| core | `commands/parse.py` | `parse` |
| classify | `commands/classify.py` | `classify` |
| assets | `commands/assets.py` | `assets` |
| html | `commands/html.py` | `html` |
| ugui | `commands/ugui.py` | `ugui` |
| fgui | `commands/fgui.py` | `fgui` |
| acceptance | `commands/build.py` | `build`、`clean` |

被否决的替代做法：各切片直接编辑 `cli.py` 追加子命令。落选原因是它使 `cli.py` 成为七路争用的热点文件，并行执行退化为串行，且任何一处合并冲突都会波及全部切片。

**清单聚合集中化**：每个阶段只写自己的阶段报告 `artifacts/demo/<NN-stage>/stage.json`，**不写** `manifest.json`。聚合函数 `manifest.aggregate(out_dir)` 由 core 提供，扫描全部 `stage.json` 合成唯一的 `manifest.json`；每个命令在完成自己阶段后调用一次聚合，因此任何时刻的 `manifest.json` 都反映当时已完成的阶段集合。

被否决的替代做法：每个切片追加写 `manifest.json`。落选原因是并发写同一文件会丢失更新，且文件的最终内容取决于阶段完成顺序，直接破坏确定性。

## 接口 / 数据 / 行为契约

### 契约 1：CLI

```
psd2ui parse <psd-path> --out <output-dir> [--variant <spec>] [--force]
```

- 框架入口 `cli.py` 只发现并加载 `commands/` 下的命令模块；`parse` 由 `commands/parse.py` 注册。
- 任一命令模块导入失败时，框架必须在标准错误中指出模块名后以非 0 退出，不得静默忽略该子命令。
- 成功退出码 0，失败非 0 且向标准错误输出可定位的原因。
- 已存在的输出目录被覆盖式写入，不追加历史。
- `--variant` 接受四类变换的组合，用于回归语料构造。

### 契约 2：IR 节点（`01-parse/layers.json`）

```json
{
  "schema": "psd2ui.layers/1",
  "canvas": { "width": 750, "height": 1334, "scale": 2, "color_mode": "RGB", "depth": 8 },
  "root": ["n000000"],
  "nodes": {
    "n000000": {
      "name": "BgColor.fillcolor",
      "kind": "pixel",
      "bbox": [0, 0, 750, 1334],
      "visible": true,
      "opacity": 255,
      "blend_mode": "normal",
      "parent": null,
      "children": []
    }
  }
}
```

- `kind` 取 `pixel` / `type` / `group` 之一。
- `bbox` 为 `[left, top, right, bottom]`，与设计稿同一坐标系。
- 节点标识形如 `n` + 6 位序号，按深度优先文档序分配。
- 降级节点额外带 `"degraded": {"reason": "...", "source_kind": "..."}`。

### 契约 3：文字数据（`01-parse/text.json`）

```json
{
  "schema": "psd2ui.text/1",
  "layers": {
    "n000012": {
      "text": "Shadow",
      "font": "Impact",
      "font_size": 66.67,
      "fill_color": "#FFC087",
      "tracking": 0,
      "leading": 0,
      "font_source": "system"
    }
  }
}
```

- `font_source` 取 `asset` / `system` / `fallback` 之一；`fallback` 时附 `requested_font`。
- 文字样式位于文字引擎数据中，而非文字类型字段——实现时须按此路径提取。

### 契约 4：图层样式（`01-parse/effects.json`）

```json
{
  "schema": "psd2ui.effects/1",
  "layers": {
    "n000005": [
      { "type": "drop_shadow", "angle": 90, "distance": 5, "size": 0, "color": "#000000", "opacity": 1.0 },
      { "type": "gradient_overlay", "angle": 90,
        "stops": [{ "position": 0.0, "color": "#00FFB4", "midpoint": 0.5 }] }
    ]
  }
}
```

- `type` 取值集合：`drop_shadow`、`inner_shadow`、`stroke`、`inner_glow`、`outer_glow`、`bevel_emboss`、`gradient_overlay`。
- 渐变叠加的全部色标必须完整保留，不得只取首尾。

### 契约 5：取色与几何特征（`01-parse/colors.json`、`01-parse/features.json`）

- 取色：对该图层不透明像素取中位数，附 `alpha` 与参与统计的像素数；无足够不透明像素时该图层不出现在取色结果中。
- 特征：输出供分类器使用的无量纲量——宽高比、填充率、圆角半径估计、四边边框是否存在及粗细、行/列像素恒定性、含文字子节点数与含图片子节点数。
- 像素数据取值域为 0..1 而非 0..255，实现时须换算后再取整，否则会把不透明图层误判为透明。

### 契约 6：清单与遥测

- 阶段报告 `<NN-stage>/stage.json`：`stage`、`status`、该阶段产物相对路径与其内容哈希、该阶段特有的清单项（如 `missing_fonts`、`degraded_nodes`、`skipped_hidden`）。每个命令写自己的一份，互不重叠。
- `manifest.json`：由 `manifest.aggregate(out_dir)` 扫描全部 `stage.json` 合成，含 `input`（相对路径 + 内容哈希）、`tool`（名称 + 版本）、`stages`（阶段名到状态）、`artifacts`（全部产物相对路径 + 内容哈希）、`missing_fonts`、`degraded_nodes`、`skipped_hidden`。**只有聚合函数写这个文件**。
- `run.json`：`run_id`、`started_at`、`stage_durations`。
- 聚合必须确定：产物清单按路径排序，阶段状态顺序固定，不含耗时与时间戳。

### 契约 7：变体规格

`--variant` 接受逗号分隔的变换名：`scramble-names`、`hide-layers`、`inject-duplicates`、`swap-fonts`。

- `scramble-names`：把全部图层名替换为确定性生成的无意义字符串（同一输入产出同一映射）。
- `inject-duplicates`：复制若干像素节点为内容完全相同的兄弟节点。
- 变换只作用于内存中的 IR 与落盘产物，原始 PSD 字节不变。

## 文件地图

| 路径 | 职责 |
|---|---|
| `pyproject.toml` | 包元数据、Python 下限 3.12、依赖（含合成扩展）、CLI 入口、pytest 配置 |
| `uv.lock` | 依赖锁定 |
| `.gitignore` | 追加对工作副本目录的显式忽略规则 |
| `src/psd2ui/cli.py` | 命令行框架：构造解析器、发现并加载 `commands/` 下的命令模块 |
| `src/psd2ui/commands/__init__.py` | 命令模块包 |
| `src/psd2ui/commands/parse.py` | `parse` 子命令的注册与实现 |
| `src/psd2ui/ir/` | IR 数据结构定义与序列化（确定性写出） |
| `src/psd2ui/parse/reader.py` | 图层树遍历与基础属性提取 |
| `src/psd2ui/parse/text.py` | 文字引擎数据提取 |
| `src/psd2ui/parse/effects.py` | 图层样式提取 |
| `src/psd2ui/parse/pixels.py` | 取色与几何特征 |
| `src/psd2ui/parse/fonts.py` | 字体探测、可用性判定与替代映射 |
| `src/psd2ui/parse/degrade.py` | 进阶特性检测与降级光栅化 |
| `src/psd2ui/manifest.py` | 阶段报告写出、清单聚合（`aggregate`）与遥测写出 |
| `src/psd2ui/variants.py` | IR 级变体变换 |
| `tests/parse/`、`tests/variants/` | 单元测试 |
| `scripts/check_determinism.py` | 重复运行比对脚本 |
| `artifacts/demo/01-parse/` | 解析产物落盘位置 |

## 执行边界

- `allowed_paths` 见 front matter；本切片不修改 `html/`、`unityproject/`、`fguiproject/`、`src/psd2ui/classify/`、`src/psd2ui/assets/`、`src/psd2ui/generate/`。
- `depends_on` 为空，可立即开始。
- 本切片建立三处会被下游使用的公共设施：`src/psd2ui/cli.py`（命令框架，按 D-6 **下游不再修改它**，改为各自新增命令模块）、`src/psd2ui/manifest.py` 的聚合函数（下游调用，不修改）与 `scripts/check_determinism.py`（acceptance 追加 `--full` 分级）。前两者因 D-6 的插件化设计而**不再构成可写争用**；`check_determinism.py` 仅 acceptance 一处后续修改，因依赖链在其后而串行，不并行冲突。
- 本切片需交付 D-6 的完整公共设施（命令框架 + 聚合函数），否则下游六份设计的 `allowed_paths` 无法成立。

## 需求与验收映射

| 需求 | 契约 | 主要路径 | 验证 |
|---|---|---|---|
| REQ-1 | 契约 1、D-6 | `cli.py`、`commands/parse.py`、`pyproject.toml` | `uv run psd2ui parse psd/demo.psd --out artifacts/demo`；AC-1 |
| REQ-2 | 契约 2 | `parse/reader.py`、`ir/` | `pytest tests/parse/test_reader.py`；AC-3 |
| REQ-3 | 契约 3 | `parse/text.py` | `pytest tests/parse/test_text.py`；AC-4 |
| REQ-4 | 契约 4 | `parse/effects.py` | `pytest tests/parse/test_effects.py`；AC-5 |
| REQ-5 | 契约 5 | `parse/pixels.py` | `pytest tests/parse/test_pixels.py` |
| REQ-6 | 契约 2–5 | `ir/`、`cli.py`、`commands/parse.py` | `pytest tests/parse/test_layout.py`；AC-1 |
| REQ-7 | 契约 6 | `manifest.py` | `pytest tests/parse/test_manifest.py`；AC-9 |
| REQ-8 | D-2、D-3 | `ir/`、`manifest.py` | `scripts/check_determinism.py`；AC-2、AC-11 |
| REQ-9 | 契约 3 | `parse/fonts.py` | `pytest tests/parse/test_fonts.py`；AC-6 |
| REQ-10 | D-4 | `parse/degrade.py` | `pytest tests/parse/test_degrade.py`；AC-7、AC-8、AC-11 |
| REQ-11 | 契约 7 | `variants.py` | `pytest tests/variants/`；AC-10 |

## 回归风险

| 风险 | 影响 | 观察方式 |
|---|---|---|
| 解析库升级改变文字引擎数据结构 | 文字五项数据缺失（AC-4） | `test_text.py` 对样本 16 个文字图层逐项断言；锁定依赖版本 |
| 合成扩展未安装 | 降级路径抛错，解析失败 | `test_degrade.py` 显式构造含进阶特性的输入；依赖清单硬性包含该扩展 |
| 像素取值域被误当 0..255 | 不透明图层被误判为透明，取色为空（AC-5） | `test_pixels.py` 断言样本背景层取色非空且等于设计值 |
| 浮点尾差破坏确定性 | 重复运行字节不一致（AC-2） | `check_determinism.py` 双次运行比对全部产物 |
| 集合迭代顺序渗入输出 | 数组顺序抖动 | 同上；测试中对多子节点图层断言稳定顺序 |
| 字体探测依赖运行环境 | 换机器后 `font_source` 变化 | `test_fonts.py` 对存在与缺失两种情形分别断言并检查缺失清单 |
| 命令框架静默忽略加载失败的命令模块 | 下游子命令消失且无报错（影响全部后续切片） | 契约 1 要求加载失败必须报错退出；`test_cli.py` 注入一个抛错的命令模块并断言退出码非 0 且标准错误含模块名 |
| 聚合清单受阶段完成顺序影响 | 破坏确定性（AC-2） | 契约 6 要求产物按路径排序、阶段顺序固定；`test_manifest.py` 以不同阶段完成顺序构造输入并断言输出一致 |
