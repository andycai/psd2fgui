---
artifact_type: design
feature_id: psd2ui-acceptance
version: 8
status: approved
approved_at: 2026-09-11T16:55:00+08:00
frd: .mozi/work/artifacts/psd2ui/2026-09-10-psd2ui-acceptance-frd.md
frd_version: 2
depends_on: [psd2ui-html, psd2ui-ugui, psd2ui-fgui]
allowed_paths:
  - src/psd2ui/commands/build.py
  - src/psd2ui/pipeline.py
  - src/psd2ui/verify/
  - tests/e2e/
  - tests/acceptance/
  - scripts/check_determinism.py
  - README.md
  - artifacts/demo/acceptance.json
verification:
  - uv run pytest tests/e2e tests/acceptance -q
  - uv run psd2ui build psd/demo.psd --out artifacts/demo
  - python3 scripts/check_determinism.py artifacts/demo --full
  - node tests/html/render_check.mjs html/demo
---

# 设计：统一入口与端到端验收

## 上游引用

- FRD：`.mozi/work/artifacts/psd2ui/2026-09-10-psd2ui-acceptance-frd.md` v2
- 切片标识：`psd2ui-acceptance`（`depends_on: [psd2ui-html, psd2ui-ugui, psd2ui-fgui]`）

本设计在 v6 基础上增加三件事：拼装结构验收（D-7）、交互可见性验收（D-8）、界面入口进入聚合清单（D-9）。v1–v6 的决策不变，其中 D-3（自动/人工分离）、D-5（规范产物只由默认调用产生）与 D-6（变体不得据规范项判失败）在本版继续适用并扩展覆盖新项。

## 架构决策

### D-1 统一入口是编排层，不重复实现任何阶段

不变。

### D-2 阶段可单独运行，编排为默认路径

不变。

### D-3 验收报告区分「自动判定」与「人工确认」

不变。人工项（FairyGUI 打开）继续只读人类写下的 `closure.json.verified === true`，任何自动信号都不参与。

### D-4 确定性检查分级

不变。

### D-5 规范产物必须由各阶段的默认调用产生

不变。

### D-6 规范验收只适用于规范产物，变体运行不得据其判失败

不变。本版新增的两项同样是规范产物项，`acceptance-not-applicable.json` 的条目集合随之从 6 条扩为 8 条。

### D-7 拼装结构验收：一项，三端各自独立结论

**问题**：v6 的六项验收覆盖了「每端的构件各自是否正确」（导入无错、描述可解析、几何一致），**没有任何一项检查「三端各自存在一个打开即见完整界面的入口产物」**——于是「50 个碎片 prefab」「50 份互相引用的组件」全部通过了验收。

**决策**：新增自动项 `screen-assembly`，对三端**分别**判定，并把三端的结论都记在同一条目里：

```json
{
  "id": "screen-assembly",
  "method": "automated",
  "status": "failed",
  "backends": [
    {"backend": "html", "status": "passed", "entry": "html/demo/index.html"},
    {"backend": "ugui", "status": "passed", "entry": "unityproject/Assets/PSD2UI/demo/Scenes/Screen.unity"},
    {"backend": "fgui", "status": "failed", "entry": "fguiproject/assets/demo/Screen.xml",
     "detail": "displayList children ['n000000', …] != tree root children ['n000002', …]"}
  ]
}
```

- 条目状态 = 三端全通过才 `passed`；任一端失败即 `failed`，且失败端的 `detail` 指名到节点。
- **不拆成三个条目**：FRD AC-3 把验收项固定为八类，「界面拼装结构」是一类；把三端拆成三项会让同一类验收在不同运行里数量不同，也会与 AC-9 的「每端独立结论」混淆成「三个独立项」。
- **不合并为一条结论**：AC-9 的反例明确排除「把三端合并成一条结论，使失败的端无法定位」，因此 `backends` 是必需字段。

三端各自的判定依据（都是**产物本身**，不是生成器的自述）：

| 端 | 判定 |
|---|---|
| html | 入口页中 `data-node` 顺序等于组件树深度优先顺序；组件树的根节点元素恰好出现一次 |
| ugui | 报告的 `screen.prefab` 与 `screen.scene` 都在磁盘上；场景文件文本中引用了根 prefab 的 guid（读 `<prefab>.meta` 得到）；`screen.nodes` 集合等于组件树节点集合 |
| fgui | 报告的 `screen.component` 在磁盘上；解析该 XML，其 `<displayList>` 的直接子项 id 序列等于组件树根的直接子节点序列 |

**边界（如实声明）**：本项检查的是**结构与入口**，不是**视觉外观**。「拼出来的界面看起来对不对」仍由人工确认承担（HTML 有渲染截图，UGUI/FGUI 无自动渲染）。不把结构断言冒充视觉验收。

### D-8 交互可见性验收：以用户可见的渲染结果判定

**问题**：v6 的 `html-fidelity` 只跑 `render_check.mjs`，而该脚本对输入框只断言了状态类与标签透明度——**从未断言输入的文字可见**，于是文字被底板整块盖住仍判通过。

**决策**：新增自动项 `interaction-visibility`，调用本切片外的既有归属脚本 `tests/html/visibility_check.mjs`（归 html 切片，与 `render_check.mjs` 同目录、共用 Playwright 安装），并追加一条产物断言：

1. 脚本以**同一聚焦状态下「有内容」与「无内容」两次裁剪截图的像素差异**判定输入文字可见（AC-10）。差异为 0 即失败。
2. 脚本以**逐列像素比对**判定滑块进度可见（AC-12），覆盖 0 / 拖拽 / `End` / `Home` 四个状态。**本切片不得自行度量填充元素的布局宽度**：`clip-path` 不改变布局盒，`getBoundingClientRect().width` 在进度 0 与 1 下都返回裁剪前的完整宽度（实测恒为 400px 不变），据此写的断言恒真或恒假。判定口径一律是「与进度 0 基线的逐列像素差异边界」，与设计 D-8「锚定用户可见产物」一致。
3. 检查 `04-html/report.json` 的 `derived` 列出了组件树中每个滑块节点的 `slider-fill`（对应 html 切片的 AC-13）。
4. 检查同一报告未出现 `fill_without_translucency` 告警——该机制依赖轨道贴图含透明度（html 设计 D-6 v5 补充），贴图全不透明时叠加两次不产生任何视觉差异。

**为什么调用外部脚本而不是在 `verify/` 里重写**：沿用 v6 的既定做法——每一项的判定由**已经拥有该判据的检查器**执行，验收只负责给出通过/失败（D-1「不重复实现」）。同时在验收层追加 3 的产物断言，是因为「报告标注了派生件」属于端到端可观察的产物事实，而不只是渲染行为。

### D-9 界面入口进入聚合清单

**问题**：v6 的聚合清单有 `outputs`（三端产物清单），但没有任何字段说明**哪个才是界面入口**。使用者拿到 297 个产物路径仍不知道从哪儿打开。

**决策**：聚合清单新增 `entries` 块，按端记录唯一入口：

```json
"entries": {
  "fgui": {"kind": "component", "path": "fguiproject/assets/demo/Screen.xml"},
  "html": {"kind": "page", "path": "html/demo/index.html"},
  "ugui": {"kind": "scene", "path": "unityproject/Assets/PSD2UI/demo/Scenes/Screen.unity",
           "prefab": "unityproject/Assets/PSD2UI/demo/Prefabs/Screen.prefab"}
}
```

写入位置复用既有的 `recompose_inventory` 钩子（v6 已用它写 `outputs`），**值一律取自各阶段的报告**而不是扫描文件系统——这正是 `outputs` 保持可重放的原因（`scripts/check_determinism.py` 会把 HTML 输出重定向到临时目录后重放，若入口从文件系统推导，重放与基准必然不一致）。

**路径前缀沿用 `outputs` 的规则**：用同一组 `target_label` / `_stripped` / `_relative_name` 归一化，使 `entries` 与 `outputs` 中的同一条目**逐字符相同**，使用者可以互相印证。

## 接口 / 数据 / 行为契约

### 契约 1：统一入口

`uv run psd2ui build <psd> --out <dir> [--mode] [--variant]` 不变。

### 契约 2：聚合清单（`artifacts/demo/manifest.json`）

新增 `entries` 键（见 D-9）。`outputs`、`stages`、`artifacts`、`missing_fonts`、`degraded_nodes`、`skipped_hidden` 不变。

- `entries` 的每个值至少有 `kind` 与 `path`；ugui 额外有 `prefab`。
- 某端报告缺少入口字段时，该端在 `entries` 中**缺席**（不是空字符串、不是伪造路径），并由写清单的过程抛出明确错误——缺少入口说明该端没有产出完整界面，这本身是必须暴露的缺陷。

### 契约 3：验收报告（`artifacts/demo/acceptance.json`）

schema 递增为 `psd2ui.acceptance/2`。条目按 FRD AC-3 的八类顺序：

| # | id | method |
|---|---|---|
| 1 | `parse-fidelity` | automated |
| 2 | `dual-mode-consistency` | automated |
| 3 | `asset-dedup` | automated |
| 4 | `html-fidelity` | automated |
| 5 | `screen-assembly` | automated（带 `backends`） |
| 6 | `interaction-visibility` | automated |
| 7 | `ugui-import` | automated |
| 8 | `fgui-open` | manual |

### 契约 4：变体回归

不变。`acceptance-not-applicable.json` 的 `items` 扩为上述 8 条，全部 `not-evaluated`，schema 保持 `psd2ui.acceptance-not-applicable/1`；其 `reason` 文案中的「the six canonical items」改为「the eight canonical items」。

### 契约 5：使用文档

`README.md` 增加一节：三端的界面入口各是什么、在哪儿、怎么打开；并说明 `manifest.json` 的 `entries` 是程序读取入口的权威字段。

### 契约 6：新增检查器接口

```python
def check_screen_assembly(out_dir, html_dist, unity_project, fgui_project) -> dict[str, dict]: ...
    # -> {"html": {"status": ..., "entry": ..., "detail": ...}, "ugui": {...}, "fgui": {...}}

def check_interaction_visibility(out_dir, html_dist, repo_root) -> None: ...
```

- 两者都在 `src/psd2ui/verify/` 内实现（结构项在 `verify/assembly.py`，可见性项在 `verify/report.py` 或同目录模块）。
- `evaluate()` 的签名新增 `fgui_project`，并把 5、6 两项纳入自动判定；任一 backend 失败即该条 `failed`。
- `items` 的 JSON 形状：无 `backends` 的条目与 v6 相同；`screen-assembly` 必有 `backends` 数组。

## 文件地图

| 文件 | 变更 | 职责 |
|---|---|---|
| `src/psd2ui/verify/assembly.py` | 新增 | 三端拼装结构判定（契约 6、D-7） |
| `src/psd2ui/verify/report.py` | 修改 | 八条目集合、`screen-assembly` 的 `backends`、`interaction-visibility` 判定、schema `/2`、文案（契约 3、4、6） |
| `src/psd2ui/pipeline.py` | 修改 | `output_entries(...)` 与 `recompose_inventory` 写入 `entries`（契约 2、D-9） |
| `src/psd2ui/commands/build.py` | 修改 | 把 `fgui_project` 传给 `evaluate`；失败清单文案覆盖新项（契约 6） |
| `tests/acceptance/test_items.py` | 修改 | 八条目顺序、`backends` 形状 |
| `tests/acceptance/test_assembly.py` | 新增 | 三端结构判定的正反例（缺入口、入口覆盖不全、displayList 不一致） |
| `tests/acceptance/test_visibility.py` | 新增 | 可见性项调用脚本、失败即 `failed`、派生件断言 |
| `tests/acceptance/test_report.py` | 修改 | schema `/2`、`not-applicable` 八条 |
| `tests/e2e/test_manifest.py` | 修改 | `entries` 块的内容与可重放性 |
| `tests/e2e/test_determinism.py` | 修改 | `entries` 参与清单比较 |
| `scripts/check_determinism.py` | 视需要修改 | 若阶段参数或文件集合需要随入口变化（预计不改） |
| `README.md` | 修改 | 界面入口一节（契约 5） |
| `artifacts/demo/acceptance.json` | 重建 | 八条目报告 |

## 执行边界

- `depends_on: [psd2ui-html, psd2ui-ugui, psd2ui-fgui]`（沿用并仍成立：三端的报告字段是本切片的输入）
- `allowed_paths`：见 front matter。**不含**三个生成器的实现路径，也**不含** `tests/html/`（可见性脚本归 html 切片）。
- 本切片**只读**上游产物：`02-classify/component-tree.json`（经三个生成器传递而来）、`04-html/report.json`、`05-ugui/report.json`、`06-fgui/report.json`，以及三端产物文件本身。这些路径都不在写白名单里。
- `verification`：见 front matter。

## 需求与验收映射

| 需求 | 验收 | 契约 | 路径 | 验证命令 |
|---|---|---|---|---|
| REQ-1 统一入口 | AC-1 | 1 | `pipeline.py` | `uv run psd2ui build psd/demo.psd --out artifacts/demo` |
| REQ-2 聚合元数据 | AC-2 | 2 | `pipeline.py` | `pytest tests/e2e/test_manifest.py` |
| REQ-3 验收报告 | AC-3 | 3 | `verify/report.py` | `pytest tests/acceptance/test_items.py` |
| REQ-4 变体回归 | AC-4 | 4 | `commands/build.py` | `pytest tests/e2e/test_variants.py` |
| REQ-5 使用文档 | AC-5 | 5 | `README.md` | 文档评审 + 按文档执行一次 |
| REQ-6 端到端确定性 | AC-6 | 2、4 | 全链路 | `python3 scripts/check_determinism.py artifacts/demo --full` |
| REQ-7 关键清单可见 | AC-7 | 2 | `manifest.py`（core） | `test_manifest.py` |
| REQ-8 界面入口可见 | AC-8 | 2、D-9 | `pipeline.py` | `test_manifest.py` |
| REQ-9 拼装结构验收 | AC-9 | 3、6 | `verify/assembly.py` | `pytest tests/acceptance/test_assembly.py` |
| REQ-10 交互可见性验收 | AC-10 | 6 | `verify/report.py` | `pytest tests/acceptance/test_visibility.py` |
| REQ-11 失败可见 | AC-11 | 3、4 | `write_report` / `write_not_applicable` | `test_report.py` 的正反例 |

## 回归风险

| 风险 | 观察方式 |
|---|---|
| 新增 `entries` 键让清单在重放中不可复现 | 值全部取自阶段报告（D-9）；`check_determinism.py --full` 实跑比对 |
| 报告 schema 变化让旧读者误解六条目为全部 | schema 递增为 `/2`；`test_items.py` 钉住八条目顺序 |
| `screen-assembly` 误把结构通过当成视觉通过 | D-7 显式声明边界；视觉仍归人工/渲染脚本，面板上不合成一句「界面正确」 |
| 结构检查读生成器自述而非产物 | 契约 6 的三端依据表：html 读入口页、ugui 读场景与 meta guid、fgui 解析实际 XML |
| 可见性项因浏览器环境差异抖动 | 判定用「两次截图是否存在差异」与比例关系（差值为 0 才失败），不用绝对像素值；(0/拖拽/End/Home) 四个状态都断言 |
| 变体运行把新项判为失败 | D-6 不变：变体运行写 `acceptance-not-applicable.json`，八条全部 `not-evaluated` |
| 人工项被自动步骤伪造 | D-3 不变；`closure.json` 已存在则不覆写 |
