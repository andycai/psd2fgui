# psd2ui 使用指南

> 本指南覆盖 psd2ui 的全部命令、参数与检查脚本，是「怎么用」的完整参考。
> 「输入 PSD 该长什么样」的唯一权威是 [`docs/psd-spec.md`](docs/psd-spec.md)；架构与产物契约的稳定事实见 [`docs/mozi/local/ARCHITECTURE.md`](docs/mozi/local/ARCHITECTURE.md)。

psd2ui 把 PSD 设计稿转换为 FairyGUI 工程。整条管线由**节点**组成，**目标**决定跑哪些节点：

| 节点 | 命令 | 产物 | 依赖 |
| --- | --- | --- | --- |
| `parse` | `psd2ui parse` | `01-parse/` | 源 PSD |
| `classify` | `psd2ui classify` | `02-classify/` | `parse` |
| `assets` | `psd2ui assets` | `03-assets/` | `parse`、`classify` |
| `ir` | `psd2ui uiir` | 输出根目录的 `uiir.json`（身份、链接、界面与包） | `parse`、`classify` |
| `fgui` | `psd2ui fgui` | `06-fgui/` 报告 + `fguiproject/` | `parse`、`classify`、`assets`（IR 引擎还要求 `ir`） |

| 目标 | 管道 | 产出 |
| --- | --- | --- |
| `fgui` | parse → classify → assets → ir → fgui | FairyGUI 工程 |

`ir` 是条件节点：只有 FGUI 的 `ir` 引擎（或 `auto` 引擎遇上声明了包的文档）才进入管道，
其余情况记为 `skipped`。图层名的作用分两处：`classify` 的 `auto` 模式不依赖命名，只用名字
派生展示名/文件名，但名字尾部的 `@状态` 标记（`@up/@down/@over/@selected/@disabled`）会让
按钮生成五页 controller（`0,up,1,down,2,over,3,selectedOver,4,disabled`）与每张状态美术的
gearDisplay；`ir` 节点消费名字尾部的标记（`#btn`、`@down` 等）决定屏幕
划分与组件语义（见 `docs/psd-spec.md` §3）。

所有命令都在**仓库根**执行；`uv run --project pyproject` 使用 `pyproject/` 的工程定义但保持当前目录不变。

## 环境要求与安装

| 依赖 | 版本 | 用途 |
| --- | --- | --- |
| Python | 3.12+ | 全部阶段（`uv` 会自行下载，不必手动安装） |
| [uv](https://docs.astral.sh/uv/) | 任意近期版本 | 安装依赖与运行命令 |
| `pyproject/.venv`（`uv sync` 产物） | 含 psd-tools 与合成用的 `aggdraw` | 全部阶段；缺它是唯一会阻断生成的项 |
| Node.js（含 npm） | 20+ | 仅 ofgui（可选的无头校验） |
| FairyGUI Editor | 6.1.4 | 仅人工确认 `fgui-open` |
| PhotoCraft（`photocraft-cli`） | 任意近期版本 | 仅库组件导出（`export_components.py`）与 `reverse --text-layers` |
| ofgui（`@openfairygui/cli`） | 0.7.0（`ofgui/package.json` 钉住） | 可选：无头查看/校验 FairyGUI 工程，流水线不调用 |
| PhotoCraft 桌面端 | 任意近期版本 | 可选：图形界面；流水线只调 `photocraft-cli` |

解析、分类、资源导出、FairyGUI 工程生成与 `uiir --check` 只依赖 Python，不需要 Node / FairyGUI Editor / PhotoCraft。

```bash
uv sync --project pyproject                       # 创建 pyproject/.venv 并安装依赖（生成只依赖这一步）
npm --prefix ofgui ci                             # 仅 ofgui 需要
uv run --project pyproject python scripts/check_env.py --strict   # 一条命令体检，缺什么就打印修复命令
```

体检脚本逐项报告上表的实际状态与缺失项的修复命令。退出码：0 可用；1 核心项缺失，或加 `--strict` 时阶段工具（Node、ofgui 等）缺失；2 参数用法错误。不带 `--strict` 只把核心项（`uv`、`uv sync` 产物）算失败；PhotoCraft 桌面端与「当前解释器版本」永远只提示，不影响退出码。

FairyGUI Editor 不在默认安装位置时，用环境变量覆盖：

```bash
# Windows（PowerShell；setx 后需新开终端）
setx PSD2UI_FAIRYGUI "D:\Tools\FairyGUI-Editor\FairyGUI-Editor.exe"

# macOS / Linux
export PSD2UI_FAIRYGUI=/Applications/FairyGUI-Editor.app/Contents/MacOS/FairyGUI-Editor
```

`PSD2UI_FAIRYGUI` 只被体检脚本读取。

## 命令总览

```text
uv run --project pyproject psd2ui --help        # 查看全部子命令
uv run --project pyproject psd2ui <command> --help
```

| 子命令 | 作用 | 前置 |
| --- | --- | --- |
| `build` | 组合节点并执行（目标只有一个：`fgui`），随后写验收报告 | 无（单份文档的入口） |
| `clean` | 删除显式列出的产物目录 | 无 |
| `parse` | 解析 PSD，写 `01-parse` 产物 | 无 |
| `classify` | 解析结果 → 组件树，写 `02-classify` | `01-parse` |
| `assets` | 导出、去重、切片图片资源，写 `03-assets` | `01-parse` |
| `fgui` | 生成 FairyGUI 工程，写 `06-fgui` 报告 | `01-parse`、`02-classify`、`03-assets` |
| `uiir` | 构建 FGUI 语义层 IR 与诊断（即 `ir` 节点） | 无 |
| `library` | 扫描组件库 PSD，写 `index.json` 并报告缺失的状态/槽位 | 无 |
| `batch` | 对多份 PSD 各跑一遍整条管道，写共享 FairyGUI 工程与 `batch.json` | 无 |
| `reverse` | 从 FairyGUI 编辑器工程还原 PSD，写 `07-reverse` | FairyGUI 工程 |

辅助脚本（见[验收与回归检查](#验收与回归检查)）：`check_env.py`、`check_determinism.py`、`check_golden.py`、`check_marker_panel.mjs`、`fgui_minimal_closure.py`、`export_components.py`、`compare_fgui_engines.py`、`check_performance.py`、`check_psd_structure.py`、`check_psd_spec.py`。

### PSD 放在哪

输入按用途分两个目录，命令拿到的路径决定文档的 `docKey`（相对项目根去扩展名），产物目录名也由文件名派生：

| 目录 | 放什么 | 例子 |
| --- | --- | --- |
| `art/screens/` | 界面文档：一屏一份，包名 = 文件名 | `art/screens/ugui-demo.psd` → `artifacts/ugui-demo/`、`fguiproject/` |
| `art/library/` | 组件库：`<包名>/` 目录或 `<包名>.psd`，`psd2ui library` 的默认扫描目录 | `art/library/Shared.psb` → `art/library/index.json` |

**这类目录下面是整个包模型的唯一来源**：`art/screens/**/<名>.psd` 是界面包 `<名>`，`art/library/<名>/` 下的所有 PSD/PSB 合起来是一个库包 `<名>`，`art/library/<名>.psd` 是库包 `<名>`。其它位置报 `PACKAGE_PATH` 错误；图层里写 `#screen`/`#lib`/`#comp` 不再声明任何东西（见 `docs/psd-spec.md` §2.2）。

移动或改名 PSD 会改 `docKey`，也就改了产物目录名与每一层的身份（见 `docs/psd-spec.md` 第 4 节）；两者不能靠 `git mv` 单独完成，必须重跑 `build`。

## build：组合管道

### 基本用法

```bash
uv run --project pyproject psd2ui build --src art/screens/ugui-demo.psd          # 唯一目标
uv run --project pyproject psd2ui build fgui --src art/screens/bag.psd          # 写明同一个目标
```

目标名决定节点子集：`ir` 只在需要的引擎下进入管道。随后运行规范验收并写
`acceptance.json`。任一节点失败立即中止，退出码非 0，标准错误指出失败的节点与其产物目录
（`node parse (01-parse) failed (exit code 1)`）；全部成功退出码 0。

产物位置按约定，不需要参数（`--fgui-project` 只是覆盖默认值的出口）：

| 端 | 位置 |
| --- | --- |
| FairyGUI | `fguiproject/`（工程文件 `game.fairy`；界面包在 `assets/<包>/Screen.xml`，其余组件在 `assets/<包>/components/`，图片在 `assets/<包>/images/`） |

### 参数

| 参数 | 取值 | 说明 |
| --- | --- | --- |
| `target`（位置） | `fgui`，可逗号分隔或多次给出 | 不给就是唯一目标 |
| `--src <path>` | 文件路径 | 源 PSD（必填） |
| `--out <dir>` | 目录，默认 `artifacts/<文档名>` | 中间产物目录（节点报告、manifest、验收报告） |
| `--fgui-project <dir>` | 目录，默认 `fguiproject` | FairyGUI 工程 |
| `--mode` | `suffix` \| `auto`（默认） | 分类模式：`suffix` 依据图层命名后缀（遗留），`auto` 只看结构 |
| `--engine` | `auto`（默认）\| `legacy` \| `ir` | FGUI 生成器 |
| `--variant <spec>` | 逗号分隔列表 | 分类前施加的 IR 级变换，见[变体运行](#变体运行) |
| `--project-root <dir>` | 目录，默认 `.` | 每层身份与 FGUI item id 的相对基准；改它等于给所有身份改名（已发布的 `ui://` 地址也会变），CI 里当常量钉住 |
| `--library-index <index.json>` | `psd2ui library` 写的索引 | 让屏幕里复制的组件归到库包（FGUI 端）：产物写跨包引用而不是副本；不带索引时同一组件按界面各存一份，见[组件库](#组件库索引与跨文件复用) |

### 界面入口

产物里有一件「打开即见完整界面」的入口：

| 端 | 入口 | 打开方式 |
| --- | --- | --- |
| FairyGUI | `fguiproject/assets/ugui-demo/Screen.xml` | FairyGUI Editor 打开 `fguiproject/game.fairy`，进入 `Screen` 组件 |

程序读取入口的权威字段是 `artifacts/ugui-demo/manifest.json` 的 `entries`：

```json
{
  "entries": {
    "fgui": {"kind": "component", "path": "fguiproject/assets/ugui-demo/Screen.xml"}
  }
}
```

入口路径逐字符出现在 `outputs` 清单里；没有可用入口时写清单过程直接报错，不会填空串。

### 产物目录结构

| 路径 | 内容 |
| --- | --- |
| `artifacts/ugui-demo/manifest.json` | 聚合清单：本次跑过的节点状态、已产出目标的产物清单、入口 `entries`、缺失字体与降级节点 |
| `artifacts/ugui-demo/uiir.json` | 语义层（仅 FGUI 的 IR 引擎运行时产出） |
| `artifacts/ugui-demo/acceptance.json` | 规范验收结论（仅规范运行产出） |
| `artifacts/ugui-demo/acceptance-not-applicable.json` | 变体运行标记（仅变体运行产出，与上一行互斥） |
| `artifacts/ugui-demo/run.json` | 运行遥测（run id、耗时；不参与确定性比对） |
| `artifacts/ugui-demo/01-parse/` | 图层、文字、样式、颜色、像素特征 |
| `artifacts/ugui-demo/02-classify/` | 组件树与分类证据 |
| `artifacts/ugui-demo/03-assets/` | 去重图片、去重记录、九宫格记录 |
| `artifacts/ugui-demo/06-fgui/` | 生成报告 |
| `artifacts/ugui-demo/06-fgui/closure.json` | FairyGUI 人工确认记录（见[人工确认项](#人工确认项-fgui-open)） |
| `fguiproject/` | FairyGUI 工程（`game.fairy`；界面包在 `assets/<包>/Screen.xml` 有 `Screen` 组件，其余组件在 `assets/<包>/components/`，图片在 `assets/<包>/images/`） |

### 变体运行

`--variant` 在分类前对 IR 施加确定性变换，用于回归实验：

| 变体 | 作用 |
| --- | --- |
| `scramble-names` | 全部图层名替换为确定性乱码（验证分类不依赖命名） |
| `hide-layers` | 按固定步长丢弃若干节点（含子树），验证跳过留痕 |
| `inject-duplicates` | 复制若干像素节点为相同兄弟（验证去重合并） |
| `swap-fonts` | 文字层轮换为文档内不同字体（缺失字体时换不可安装字体，验证降级可见） |

```bash
uv run --project pyproject psd2ui build --src art/screens/ugui-demo.psd \
    --variant scramble-names,inject-duplicates
```

变体运行的语义与规范运行有明确分界：

- **不评估**规范验收：退出码只由阶段成败决定；产出 `acceptance-not-applicable.json`，逐项写明 `not-evaluated` 及原因。
- **会覆盖**规范产物（`fguiproject/`）。回归实验请用 `pytest tests/e2e/test_variants.py`，它把每个变体隔离到各自临时目录。
- 判断变体运行成功看退出码或 `manifest.json` 的 `stages`；判断规范产物达标看 `acceptance.json`。

### 验收报告（五项）

规范运行的 `acceptance.json` 固定五项，每项带 `method` 与 `status`：

| 项 | method | 说明 |
| --- | --- | --- |
| `parse-fidelity` | automated | 解析产物与源 PSD 的图层数、文字图层数、画布尺寸一致 |
| `dual-mode-consistency` | automated | 黄金判据：auto 与 suffix 两模式的组件树在 type/children/bbox 上一致 |
| `asset-dedup` | automated | 去重记录确有合并组，且九宫格复用同一资源 |
| `screen-assembly` | automated | FairyGUI 显示列表匹配组件树——入口唯一、每个子组件都在产物里；失败时在 `backends` 中指名 |
| `fgui-open` | manual | 人工确认项，见下节 |

任一失败即退出码非 0。

`screen-assembly` 判定的是**结构与入口**，不是视觉外观；「拼出来的界面看起来对不对」由人工
确认承担，绿色的结构结论不得当成视觉验收。

### 人工确认项 `fgui-open`

FairyGUI Editor 无法无人值守驱动，此项没有自动判定，在此之前固定为 `pending`：

```bash
python3 pyproject/scripts/fgui_minimal_closure.py   # 默认写到 .tmp/fgui-minimal，可用参数指定目录
```

它会把最小可验证工程写到 `.tmp/fgui-minimal`（可传一个目录参数指定位置）并打印全部文件路径：

1. 在 FairyGUI Editor 中打开该工程，确认无解析失败或资源缺失；
2. 把观察结果写入 `artifacts/ugui-demo/06-fgui/closure.json`，将 `verified` 置为 `true`。

任何自动步骤都不会把它置为 `passed`——报告里的绿色结论必须来自真实的确认。生成命令不覆盖已存在的人工记录。

## 单独运行某个节点

`build` 之外的每个子命令就是单个节点，调试时可只重跑关心的那一个。节点按顺序读上游产物，
前面的节点必须已跑过（`psd2ui uiir` 就是 `ir` 节点的命令名）：

```bash
uv run --project pyproject psd2ui parse    art/screens/ugui-demo.psd --out artifacts/ugui-demo
uv run --project pyproject psd2ui classify --out artifacts/ugui-demo --mode auto
uv run --project pyproject psd2ui assets   --out artifacts/ugui-demo
uv run --project pyproject psd2ui uiir     art/screens/ugui-demo.psd --out artifacts/ugui-demo --assets
uv run --project pyproject psd2ui fgui     --out artifacts/ugui-demo --project fguiproject
```

各阶段独有参数：

| 命令 | 参数 | 说明 |
| --- | --- | --- |
| `parse` | `--variant <spec>` | 同 build 的变体变换 |
| `parse` | `--force` | 接受但无效（parse 总是原地覆盖），仅为与其他阶段对称 |
| `classify` | `--mode suffix\|auto` | 分类模式（默认 auto） |
| `classify` | `--scramble-names` | 分类前把图层名替换为确定性乱码 |
| `assets` | `--enable-phash` | 额外合并感知相似的图片（默认只合并逐字节相同者） |
| `assets` | `--phash-threshold <ratio>` | `--enable-phash` 生效时的相似度阈值 |
| `fgui` | `--name <name>` | 该文档的包目录名（默认取文档名） |
| `fgui` | `--project <dir>` | FairyGUI 工程目录，不存在则创建，存在则原地刷新 |
| `fgui` | `--engine auto\|legacy\|ir` | `auto`（默认）按文档是否声明包选择引擎；`legacy` 强制一文件一包；`ir` 只读 `uiir.json`（需先 `uiir --assets`） |

`build` 不带 `--variant` 时各节点均用默认参数；单独运行节点时的非默认参数（如 `classify --mode suffix`）生成的目录无法被确定性检查按默认参数重放复现，会如实报告不一致。只出一端或两端的运行，报告里只有与这些目标相关的验收条目。

## clean：删除产物

从零重建前清空产物。`clean` 只删除**逐个显式给出**的目录，无默认值、不接受通配符（含 `*`、`?`、`[` 的参数被拒绝，退出码 2），且要么全删、要么不删——任一路径被拒绝时全部不动。它同样拒绝删除仓库检出本身或其祖先目录（`.`、`..` 也会因此被拦下）：

```bash
uv run --project pyproject psd2ui clean \
    --products artifacts/ugui-demo fguiproject
```

## 组件库：索引与跨文件复用

一个界面要复用另一份 PSD 里的组件时，两份文档之间只有两件东西能对得上：**链接的文件**与**逐字节相同的副本**。组件库为这两条路准备索引与归属。

**声明。** kit 的包名由路径给出：`art/library/<包名>/` 目录下的每份 PSD/PSB 都归这个包，`art/library/<包名>.psd` 一份文件一个包。库文档的**顶层组或智能对象各是一个组件**，组件 id = 图层名去掉标记后的 base；顶层只有一个组、且它的直接子层全是组时，那个组是透明容器。状态层与 `#slot` 在组件内部声明，判定规则见 [`docs/psd-spec.md`](docs/psd-spec.md) §7.4.1。

**建索引。** 索引回答两件不打开每份 kit 也能回答的问题：这个组件 id 存在吗、属于哪个包；哪些组件还缺状态层。库目录是约定的位置（给一个只放 kit PSD 的目录，`art/library` 是默认值；不存在就先建目录并把 kit 放进去——放在 `library/` 之外的 PSD 会被报成「不在约定目录下」）：

```bash
uv run --project pyproject psd2ui library art/library                      # 扫描目录，写 art/library/index.json
uv run --project pyproject psd2ui library art/library --check              # 只报告；库不一致时退出码 1
uv run --project pyproject psd2ui library art/library --project-root . \
    --screen shop=artifacts/shop/uiir.json --min-references 2              # 顺带统计引用次数
```

| 参数 | 说明 |
| --- | --- |
| `dir`（位置） | 扫描目录（默认 `art/library`）；递归找 `.psd`/`.psb`，包来自路径段（`<包名>/` 或 `<包名>.psd`） |
| `--out <index.json>` | 索引路径（默认 `<dir>/index.json`） |
| `--project-root <dir>` | 索引里记录的路径相对谁（默认 cwd）；与 `build --project-root` 用同一个值 |
| `--check` | 不写文件；目录里有 PSD 不在 `library/` 约定下、组件 id 重复（同文件或跨文件）、id 不能当文件名、库文档没有可导出的顶层组或智能对象时退出码 1 |
| `--screen name=ir.json` | 可重复；从给定的 `uiir.json` 数引用次数 |
| `--min-references <n>` | 配 `--screen` 用，只报引用至少 n 次的组件（默认 2） |

索引 schema 是 `psd2ui.library/1`：每个组件记 `package`、`file`、`states`、`slots`、`size`、`shape_hash`（结构指纹，不含像素；§2.4.14 的第 2 层靠它）；智能对象另记 `uid` 与 `content_hash`（payload 的 sha256，第 1 层靠它）。组形式的组件没有 payload，所以只有 `shape_hash`，没有 `content_hash`。

退出码：0 干净退出；1 库不一致（上面 `--check` 列的四种）；2 目录里一个 `.psd`/`.psb` 都找不到（用法错误，不是「库是空的」）。

**构建时带上索引：**

```bash
uv run --project pyproject psd2ui build fgui --src art/screens/shop.psd \
    --project-root . --library-index art/library/index.json
```

（`art/screens/shop.psd` 是示例路径，换成实际的界面文档。）

- 界面里**复制**来的组件按内容认回 kit 的定义，分三层：内容一致 → 实例；只有文字不同 → 实例加上文字覆盖；差异里含美术（颜色、图片、尺寸）→ 保留本地组并报 `LIB_COPY_DIVERGED`（判据见 [`docs/psd-spec.md`](docs/psd-spec.md) §2.4.14）。命中之后 kit 文档被读进同一次运行并作为独立包写出，界面那一侧写的是**跨包引用**（`src`/`pkg`/`fileName`），不是组件的副本。这条需要 `ir` 节点（`--engine ir`，或 `auto` 遇上包路径下的文档）；
- 复用只能**跨文件**：一个 PSD 就是一个包，屏所在的那份文档里没有「本文件的库」，要复用的结构得放进 `art/library/` 下的另一份 kit。索引的作用是告诉构建该读哪几份 kit，并省掉逐个扫描；
- 不带索引时同一组件在每个界面各存一份，包之间互不认账；链接的智能对象走链接路径，不受影响；
- 哈希与 id 都对不上的组件报 `LIB_UNKNOWN_COMPONENT` 警告，并按图片处理（本身就带标记、或被多处引用的对象不报：它不靠库就已是组件）。

仓库里的例子：`art/library/UICommon.psd` 的包是 `UICommon`（路径给的），`UICommon #lib` 是透明容器，组件是它里面的 `危险按钮`；`art/screens/ugui-kit-demo.psd` 的七个控件全部来自 `art/library/ugui-kit/`，其中 `BlueBt` 在屏里放了两次（一次原名、一次 `BlueBt 副本`），两次都认成同一个组件的实例；`art/screens/Main.psd` 屏里的 `图标按钮引用` 是 `art/library/uiir-demo/` 里 `图标按钮` 的实例，文字被覆盖成「复制」，走的是「内容一致 + 文字覆盖」那一层。这些命令都带索引：

```bash
uv run --project pyproject psd2ui build fgui --src art/screens/Main.psd \
    --library-index art/library/index.json
```

索引不会自动刷新：kit 改了就要重跑 `psd2ui library`，否则构建按旧哈希与旧 id 归并。

**把组件写成可链接的文件（可选）。** 链接智能对象指向的是一个文件，所以 kit 里的组件要先导出成 `<组件 id>.psd`：

```bash
uv run --project pyproject python pyproject/scripts/export_components.py \
    art/library/通用按钮库.psd --out art/library/Common/components
```

`--only <id…>` 只导指定组件，`--dry-run` 只打印。这个脚本驱动 `photocraft-cli`（psd-tools 不能给 PSD 加图层），PATH 上没有它时退出码 2。它写的 `index.json`（schema `psd2ui.component-export/1`）是给界面核对引用用的，**不是** `build --library-index` 认的那份；后者只能由 `psd2ui library` 生成，schema 是 `psd2ui.library/1`，两者混用会在读取时报错。

## batch：一次构建多份 PSD

`build` 只服务一份文档（它的验收报告回答「这一个界面对不对」）。生产上要的是很多份文档共用一个工程，`batch` 加的就是这层编排。

```bash
uv run --project pyproject psd2ui batch art/screens/Main.psd art/screens/Popup.psd --out artifacts/batch
uv run --project pyproject psd2ui batch art/screens/a.psd art/screens/b.psd --out artifacts/batch \
    --fgui-engine ir --dry-run
```

- 位置参数给文件或目录；目录只取第一层 `.psd`，按路径排序并去重（顺序不依赖 shell 展开）；
- 每份文档写 `<out>/<目录名>/`，目录名由文件名派生：合规的 ASCII 名字直接用，其余换成内容无关的 `doc-<8 位哈希>`（不改 PSD 名，也不音译）。产物共享：FairyGUI 工程（`--fgui-project`，默认 `fguiproject`），各阶段把自己的产物按目录名归档；
- 两份文档的目录名相同会在开跑前报错——否则后者会静默覆盖前者；
- 一份失败不影响其余：失败被记录、运行继续，退出码仍为 1；`--stop-on-error` 改为遇第一个失败就停；
- `--dry-run` 只打印「文档 → 输出目录 → 页面目录」；
- 汇总写在 `<out>/batch.json`（schema `psd2ui.batch/1`）：每份文档的 `status`、`stages`、`error`、`seconds`，以及 `counts`。

| 参数 | 说明 |
| --- | --- |
| `--out <dir>` | 必填；每份文档的子目录与 `batch.json` 都写在这里 |
| `--fgui-project <dir>` | 共享工程目录（默认 `fguiproject`） |
| `--mode`、`--variant` | 同 `build` |
| `--fgui-engine legacy\|ir` | 默认 `legacy`（注意与 `build --engine` 的默认 `auto` 不同） |
| `--stop-on-error`、`--dry-run` | 见上 |

它故意一次只跑一份文档：多份文档写同一个 `fguiproject/`，同时进行会互相覆盖；并行是另一次变更，不是一个开关。

## reverse：从 FairyGUI 工程还原 PSD

唯一反向的命令：读 FairyGUI 编辑器工程（`.fairy` + `assets/`），按编辑器的 displayList 写 PSD——一次放置成为一个图层组，图片仍是图片，文本默认画成图片，`--text-layers` 时才写成可编辑文字层。产物写 `<out>/07-reverse/<包目录>/`。

```bash
uv run --project pyproject psd2ui reverse fguiproject --out artifacts/reverse \
    --screen demo/Screen.xml
uv run --project pyproject psd2ui reverse fguiproject --out artifacts/reverse --all
```

| 参数 | 说明 |
| --- | --- |
| `project`（位置） | 含 `.fairy` 的 FairyGUI 工程目录 |
| `--out <dir>` | 必填；产物写 `<out>/07-reverse/` |
| `--screen <组件>` | 可重复；要还原的组件描述，如 `demo/Screen.xml`（组件名在工程里不唯一，接受 `包目录/组件名`） |
| `--all` | 还原每个包里的每个组件（此时忽略 `--screen`） |
| `--text-layers` | 文字写成可编辑文字层，需要 `photocraft-cli`；不带时画成图片，不需要外部工具 |
| `--check` | 重新打开每份产物，与写出时的计划逐层比对 |
| `--roundtrip` | 把产物喂回正向管道，与原始工程做结构比对（闭环）；慢，但不需要 FairyGUI Editor |
| `--compare <dir>` | 与目录里的同名参考 PSD（`<dir>/<包>/<名>.psd`）比对合并图，差值按「本片不绘制的元素 + 文本」归因，报告残差 |

`--screen` 与 `--all` 至少要给一个，否则退出码 2。任一份还原失败，或调用者要求的检查失败，退出码都是 1（产物仍然写出）。`--text-layers` 需要 PATH 上有 `photocraft-cli`，缺失时命令在写任何产物之前就失败，不会留下一半可编辑层、一半位图的目录。

### 闭环验证 `--roundtrip`

`--text-layers --roundtrip` 是唯一能判定「还原是否忠实」的检查：它把产物重新喂回
parse → classify → assets → fgui，再由一个对还原过程一无所知的读取器比较两端。重建产物写在
`<out>/07-reverse/.roundtrip/` 下，不碰仓库里的规范产物。

比较的规则由「观看者能看见什么」决定：

- 位置与图片按像素精确比对。图片的 alpha 精确、颜色只在可见处比（PSD 在透明像素背后
  存 0，PNG 存原色，两者看不出差别）；
- 文本按**对齐锚点**比对而非包围盒。PSD 文本层携带的是墨迹范围，不是声明框，居中文本
  回来会变窄而左边移动，但中心不动；
- 字号、字色、字体族、对齐方式逐项精确比对。唯一被单独归类的是 `font-substituted`：
  还原自己已经报告过的字体替换，写进报告而不是悄悄放过。

demo 屏实测：3 处差异，全部是 `PingFang SC` 在本机不存在导致的替换；图片、位置、图层
树零差异。

每次运行都写 `report.json`：写出的层数与组数、未能绘制的元素及原因、字体替换、结构
检查结论、像素残差、闭环差异。

## uiir：FGUI 语义层（零命名链路）

`psd2ui uiir`（管道里的 `ir` 节点）把 PSD 解析为 FGUI 语义层：稳定身份（`layer_id` / 智能对象 `unique_id`）、智能对象链接、屏幕与包划分，以及决定「能否生成」的诊断。它**不写 FairyGUI 工程**。图层名尾部的标记（`#btn`、`@down`、`@page:x`）在这条链路里实际决定语义，词表与结构要求的唯一权威是 [`docs/psd-spec.md`](docs/psd-spec.md)。

### 包怎么划

包只由路径给出，与图层名无关（详见 `docs/psd-spec.md` §2.2）：

| 路径 | 包 |
| --- | --- |
| `art/screens/**/<名>.psd` | 界面包 `<名>`（`screens/` 下的子目录不参与命名） |
| `art/library/<名>/` 下的每份 `.psd`/`.psb` | 库包 `<名>`（一个包的多个文件共享一套 uid） |
| `art/library/<名>.psd` | 库包 `<名>` |
| 其它 | 声明不了包：`PACKAGE_PATH` 错误 |

一个 PSD 就是一个包，一张画布就是那个包的全部内容：界面包在包根生成 `Screen` 组件，库包只有组件与图片。图层名里的 `#screen`/`#lib` 不再声明包，`#comp` 已取消（三个 token 仍会被剥掉，但不再决定任何东西；写了会报 `UNKNOWN_MARKER` 以外无其它效果）。

**`build` 也按这条规则出包。** `build` 的 fgui 阶段用 `--engine auto`（默认）：路径承诺了包的文档（`screens/` 或 `library/` 下）由语义层生成，一个文档一个包；不在约定下的旧文档仍按一文件一包走 legacy 引擎，产物与从前逐字节相同。

### 检查输入 PSD（不写任何文件）

```bash
uv run --project pyproject psd2ui uiir art/screens/ugui-demo.psd --check
```

只报诊断与退出状态：有错误码退出码 1，干净退出码 0。可指定项目配置与项目根：

```bash
uv run --project pyproject psd2ui uiir art/screens/ugui-demo.psd --check \
    --project ui_project.json --project-root .
```

诊断码分两级：**错误码**（如 `LAYER_ID_MISSING`、`PACKAGE_PATH`、`LINK_MISSING`、`EFFECT_UNSUPPORTED`）阻断构建；**警告码**（如 `FONT_FALLBACK`、`RENDER_FALLBACK`、`UNKNOWN_MARKER`）不阻断但必须全部可见。完整闭集见 `psd-spec.md` 第 7 节。

### 构建产物

```bash
uv run --project pyproject psd2ui uiir art/screens/ugui-demo.psd --out artifacts/uiir
```

写入 `--out` 指定的目录（`--out` 与 `--check` 互斥）。主要产物：

| 路径 | 内容 |
| --- | --- |
| `<out>/uiir.json` | 语义层 IR：身份、链接、屏幕、包图 |
| `<out>/manifest.json` | 语义层清单：文档哈希、包、开关与诊断计数（逐字节确定，可比对） |
| `<out>/diagnostics.json` | 本次的全部诊断（错误与警告） |
| `<out>/spec.json` | 布局报告：`docs/psd-spec.md` §2.7 的结构发现（码表与 7.2/7.3 分开） |
| `<out>/psd2ui-assets/` | `--assets` 时的图片切片（一张图一个 PNG）；`uiir.json` 的 `assets` 块记录每个资源被谁用 |
| `<out>/render/` | `--render` 时的逐层 PNG 与 `render/render.json` |
| `<out>/screen/<name>.json` | 屏幕比对报告（`--screen` 时） |
| `<out>/screen/<name>-diff.png` | 差异图 |
| `<out>/baseline-a.json`、`baseline-b.json` | 渲染基线报告 |

### 项目配置

`--project ui_project.json` 声明项目级选项，缺文件时用默认：

- `design`：设计分辨率（默认 1920×1080）；
- `names`：PSD 的 doc_key → 产物名（ASCII 标识符）；
- `owners`：组件 uid → 拥有它的包；
- `font_map`：字体替换表。

链接智能对象的目标不再受库根限制；组件库包由目标 PSD 的**路径**声明（`library/<名>/` 或 `library/<名>.psd`）。文件存在但畸形时构建直接报错，不静默回退默认。

### 库索引与布局检查

| 参数 | 说明 |
| --- | --- |
| `--library-index <index.json>` | `psd2ui library` 写的索引。被索引认领的组件 id 归库包所有，屏幕里的副本按 payload 哈希回到定义；kit 文档因此被读进同一次运行并作为独立包写出 |
| `--project-root <dir>` | 所有 `docKey` 与身份的相对基准（默认 `.`）；与 `build --project-root` 同义，两边必须用同一个值 |
| `--strict-structure` | `docs/psd-spec.md` §2.7 的布局发现变为阻断；不带它时只报告，退出码仍只看管道诊断 |

不带 `--library-index` 时库包不会因副本被拉进本次运行；直接链接的文档仍按链接关系登记（只登记定义，不生成内容）。

### 渲染与基线

```bash
uv run --project pyproject psd2ui uiir art/screens/ugui-demo.psd --out artifacts/uiir \
    --render \
    --baseline-a artifacts/uiir-prev/render \
    --baseline-b artifacts/ps-render/render
```

| 参数 | 说明 |
| --- | --- |
| `--render` | 每层导出一张 PNG，写 `render/render.json` |
| `--backend psd_tools\|photoshop` | 请求的渲染器；无 Photoshop 时报 `RENDER_FALLBACK` 并回退 |
| `--baseline-a <dir>` | 同后端上一次渲染目录，**阻断性**基线（逐层不一致即失败） |
| `--baseline-b <dir>` | Photoshop 渲染目录，**非阻断**漂移报告 |

### 屏幕比对

```bash
uv run --project pyproject psd2ui uiir art/screens/ugui-demo.psd --out artifacts/uiir \
    --screen demo=screenshot.png --screen-threshold 16
```

| 参数 | 说明 |
| `--screen-threshold 0-255` | 单通道差超过该值算不同像素（默认 16），报告附带完整曲线 |
| `--screen name=path` | 可重复。把名为 `name` 的屏幕与一张设计分辨率的 PNG 比对，写 `screen/<name>.json` 与 `<name>-diff.png`。真值是 PSD 存盘时写入的合并图，**不需要 Photoshop**；`path` 传 `psd_tools` 则改用 psd-tools 重画整画布（不导出逐层 PNG） |

## 验收与回归检查

以下命令都在仓库根执行。

```bash
# 单元与端到端测试（全量）
uv run --project pyproject pytest -q

# 端到端、变体回归与验收项
uv run --project pyproject pytest pyproject/tests/e2e pyproject/tests/acceptance -q

# 环境体检：缺项打印修复命令；--strict 连阶段工具（Node、ofgui...）也当失败
uv run --project pyproject python scripts/check_env.py --strict

# 确定性检查：--quick 只重放比对 01-parse；默认重放全部阶段并比对阶段目录与 manifest.json
python3 pyproject/scripts/check_determinism.py artifacts/ugui-demo --quick
python3 pyproject/scripts/check_determinism.py artifacts/ugui-demo
# --full 再比对规范产物 fguiproject/
python3 pyproject/scripts/check_determinism.py artifacts/ugui-demo --full

# 黄金判据（AC-3）：命名模式 vs 乱码命名模式，组件树 type/children/bbox 逐节点一致
uv run --project pyproject python pyproject/scripts/check_golden.py artifacts/ugui-demo

# 面板短码语法：从 Tools/PSScripts/FGUIZeroNaming.jsx 抽出 parseName/composeName 做断言
# （短码贴名字写，不加分隔符；九宫格不再是短码，改为构建期自动检测；需 node）
node pyproject/scripts/check_marker_panel.mjs

# 组件库自检：库不一致时退出码 1（不在 library/ 约定下、组件 id 重复、id 不能当文件名、没有可导出的顶层组或智能对象）
uv run --project pyproject psd2ui library art/library --check

# 结构检查（库模式一套码表，见 docs/psd-spec.md §7.4）
uv run --project pyproject python scripts/check_psd_structure.py art/library/通用按钮库.psd --library
uv run --project pyproject python scripts/check_psd_structure.py --list-codes

# 两个 FGUI 引擎对同一份 PSD 的差异清单（报告，不是门禁）
uv run --project pyproject python scripts/compare_fgui_engines.py art/screens/ugui-demo.psd

# 阶段耗时基线（报告，不是门禁；取多轮中位数）
uv run --project pyproject python scripts/check_performance.py art/screens/ugui-demo.psd
```

退出码即判定：0 通过；非 0 时输出指名失败项。确定性检查按各阶段**默认参数**重放，被检查目录必须由默认调用产生。

## 常见注意事项

1. **产物与遥测分离**：`manifest.json` 必须逐字节确定（可比对），`run.json` 每次运行可变。判断两次运行是否等价比对前者，忽略后者。
2. **确定性口径**：FairyGUI 工程原地刷新，同一份文档同一次输入两次运行逐字节一致；换引擎或换 `--project-root` 才会改变产物。
3. **隐藏层两链不同**：uiir 链保留带状态/`#keep` 标记的隐藏层；build 链（含 `auto` 模式）整棵丢弃隐藏层。
4. **suffix 模式是遗留**：仅 `build --mode suffix` 消费 v1 后缀词表（`.btn`、`.sv`…）；uiir 链不识别这些后缀。新 PSD 按 `psd-spec.md` 第 3 节标记表达语义。
5. **组件类型判定不依赖命名**（build `auto` 模式）：改图层名不影响产物结构；内容相同的图片合并为同一份资源，合并只认结构等价（九宫格角区/边区逐字节相等且 border 相同）。
6. **变体运行覆盖规范产物**：`build --variant` 仍写 `fguiproject/` 的规范位置，做完变体实验后要重建规范产物请重跑不带 `--variant` 的 `build`。
7. **FairyGUI 人工项**：`fgui-open` 只认 `06-fgui/closure.json` 的 `verified` 字面真值；没有人工确认前它是 `pending`，不代表失败，也不代表通过。
8. **本机无 Photoshop 属预期**：逐层渲染会记 `RENDER_FALLBACK` 警告（psd-tools 只画描边一类样式）；整屏真值（PSD 内置合并图）不需要 Photoshop。
9. **组件库索引会过期**：`psd2ui library` 写的 `index.json` 不会跟随 kit 变动；改了 kit 就重跑，否则构建按旧哈希与旧 id 归并，报出来的 `LIB_UNKNOWN_COMPONENT` 也指向旧结论。
10. **`--project-root` 是常量，不是偏好**：它决定每层身份与 FGUI item id，进而决定 `ui://` 地址；CI 与本地必须给同一个值，否则同一份文档得到两套身份。
11. **跨包引用只在带索引时产生**：不带 `--library-index` 时界面里的副本各自成组件、不指向库包；`reverse` 与 `batch` 都不消费索引。
