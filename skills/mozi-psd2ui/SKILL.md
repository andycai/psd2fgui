---
name: mozi-psd2ui
description: 用 psd2ui 把 PSD 设计稿转成 FairyGUI 工程，检查输入 PSD 是否符合规范，排查转换失败、产物确定性与验收项。用户提到 psd2ui、psd2fgui、PSD 转 FairyGUI、uiir、图层标记（#btn/@down/#screen）、构建失败时使用。
disable-model-invocation: true
---

# mozi-psd2ui

一份 PSD → FairyGUI 工程（本仓库只有这一端）。解析与分类分离，组件类型默认由结构判定而非图层命名。**所有命令都在仓库根执行**，用 `uv run --project pyproject`（只换工程定义，不改当前目录）；在 `pyproject/` 里执行会把产物路径落错位置。

## 开工前读什么

| 问题 | 读 |
| --- | --- |
| PSD 该怎么命名、怎么摆结构 | [`docs/psd-spec.md`](../../docs/psd-spec.md) §1–3（零命名 + 标记词表）与 §2（输入硬性要求） |
| 某条命令的参数与产物 | [`USAGE.md`](../../USAGE.md) |
| 产物契约与不允许破坏的不变式 | [`docs/mozi/local/ARCHITECTURE.md`](../../docs/mozi/local/ARCHITECTURE.md) |

**不做**：不手改 `artifacts/` 下的生成物；不替用户把 `closure.json` 的 `verified` 置真；不在没有复现的情况下改生成器。

## 选链路

| 目标 | 命令 | 关键产物 |
| --- | --- | --- |
| 走整条管道 | `psd2ui build --src art/screens/<name>.psd` | `artifacts/<name>/`、`fguiproject/` |
| 写明目标 | `psd2ui build fgui --src art/screens/<name>.psd` | 同上（唯一目标） |
| 只验证 PSD 能否构建 | `psd2ui uiir <psd> --check` | 无（stdout 诊断 + 退出码） |
| 只验证图层层级（v1 结构） | `python scripts/check_psd_structure.py <psd\|dir>` | 无 |
| 多份 PSD 批量 | `psd2ui batch <psd...> --out artifacts/batch` | 每文档一个子目录 + 汇总 |
| 生成 FGUI 语义层 IR | `psd2ui uiir <psd> --out artifacts/uiir [--assets]` | `uiir.json`（+ 资源） |
| 组件库索引 | `psd2ui library <目录，默认 art/library>` | `index.json` |
| FGUI 工程反向还原 PSD | `psd2ui reverse <fairy-project> --out <dir> --all` | `<out>/07-reverse/` |

默认分类模式 `auto` 只看结构；`--mode suffix` 是 v1 遗留词表，只用于旧基线。

## 配方

### 1 先把输入问题挡在生成之前

```bash
uv run --project pyproject psd2ui uiir art/screens/<name>.psd --check
uv run --project pyproject python scripts/check_psd_structure.py art/screens/<name>.psd
```

判据分两步，别把两者混成一个退出码：

- `uiir --check` 退出码 0 = 没有阻断性诊断。错误码（`LAYER_ID_MISSING`、`PACKAGE_MARKER_NOT_GROUP`、`LINK_MISSING`、`EFFECT_UNSUPPORTED` …）阻断构建；警告码（`RENDER_FALLBACK`、`UNKNOWN_MARKER` …）不阻断但必须逐条转述给用户，不许静默略过。码表闭集见 `docs/psd-spec.md` §7。
- `check_psd_structure.py` 退出码：0 通过、1 有错误（`--strict` 下警告也算）、2 用法错误或目录内没有 PSD。
- `uiir --check` 报出的 `LAYOUT_*`（§2.7 包布局）默认**只报不阻**，退出码仍是 0；要它失败加 `--strict-structure`。所以「退出码 0」不等于「布局合规」。`--check` 不写任何文件；要 `spec.json` 或 `uiir.json` 才给 `--out`。

### 2 走整条管道

```bash
uv run --project pyproject psd2ui build --src art/screens/<name>.psd   # 全部节点
uv run --project pyproject psd2ui build fgui --src art/screens/<name>.psd
```

判据：退出码 0，`artifacts/<name>/manifest.json` 的节点状态为成功，`entries` 里 `fgui` 的入口在。任一节点失败会立即中止并在 stderr 指名节点与其产物目录。产物位置按约定，不需要参数：`artifacts/<name>/`、`fguiproject/assets/<name>/Screen.xml`。

### 3 失败定位

- 看 `manifest.json` 的节点状态确定是哪个节点（`run.json` 只有遥测，别当判据）；上游产物已在时只重跑该节点，不要在整条链路上盲试：

```bash
uv run --project pyproject psd2ui parse    art/screens/<name>.psd --out artifacts/<name>
uv run --project pyproject psd2ui classify --out artifacts/<name> --mode auto
uv run --project pyproject psd2ui assets   --out artifacts/<name>
uv run --project pyproject psd2ui fgui     --out artifacts/<name> --project fguiproject
```

- 诊断里的 `doc_key` / 产物名与 PSD 文件名不是一回事。中文文件名会报 `NAME_NOT_IDENTIFIER`，模型不替用户音译；要改就在 `ui_project.json` 的 `names` 里显式给 ASCII 名，先问用户。

### 4 验收（改动生成器或交付产物前必跑）

```bash
uv run --project pyproject pytest -q                                   # 全量
uv run --project pyproject pytest pyproject/tests/e2e pyproject/tests/acceptance -q
python3 pyproject/scripts/check_determinism.py artifacts/<name>        # 默认 --quick 比对 01-parse
python3 pyproject/scripts/check_determinism.py artifacts/<name> --full # 再比对 fguiproject/
```

退出码即判定。确定性检查按各阶段**默认参数**重放，被检查目录必须由默认调用产生。

### 5 人工项收尾

`fgui-open` 无自动判定，固定 `pending`：先产出最小工程给人打开（`python3 pyproject/scripts/fgui_minimal_closure.py`，默认写 `.tmp/fgui-minimal`），只有人确认后，才由人把结论写进 `artifacts/<name>/06-fgui/closure.json` 的 `verified`——任何自动步骤都不得把它置为 `passed`。

## 硬规则

- **确定性契约**：`manifest.json` 必须逐字节确定（输入哈希、阶段状态、产物清单与哈希），`run.json` 允许逐次变化；所有 JSON 经 `ir/serialize.py` 写出（键排序、缩进 2、`ensure_ascii=False`、末尾换行），新字段不要绕过它。
- **清单只有一个写者**：各阶段只写自己的 `<out>/<NN-stage>/stage.json`，聚合只由 `manifest.aggregate()` 写，哈希从磁盘重算。
- **解析不分类**：`parse/` 只说「有什么」，组件类型只在 `classify/`；生成器只吃分类产物，不回读解析结果补信息。
- **资源合并只认结构等价**（九宫格角区/边区逐字节相等且 border 相同），禁止相似度 + 颜色容差。
- **隐藏层两链不同**：`uiir` 链保留带 `@状态`/`@page:`/`#keep` 的隐藏层；`build` 链整棵丢弃。
- **确定性口径**：同输入、同参数、同 `--project-root` 的两次运行必须逐字节一致；换引擎或换 `--project-root` 才会改变产物。
- **产物目录**：`--variant` 会覆盖规范产物（仍写 `fguiproject/` 的固定位置），实验后要重建不带变体的那一份；`clean` 只删显式列出的目录，无通配符、无默认值，要么全删要么不删。
- **本机通常没有 Photoshop**：逐层渲染记 `RENDER_FALLBACK`，整屏真值用 PSD 内置合并图，不需要 Photoshop。

## 交付时怎么报

行为或结构变更要标证据级别：`实测`（跑过命令，附命令与退出码）/ `推断`（追代码得出）/ `猜测`。只写「已修复」不算完成——给出可复跑的命令和它的输出。
