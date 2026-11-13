---
artifact_type: design
feature_id: psd2ui-fgui
version: 3
status: approved
approved_at: 2026-09-11T16:43:39+08:00
frd: .mozi/work/artifacts/psd2ui/2026-09-10-psd2ui-fgui-frd.md
frd_version: 2
depends_on: [psd2ui-core, psd2ui-classify, psd2ui-assets]
allowed_paths:
  - src/psd2ui/generate/fgui/
  - src/psd2ui/commands/fgui.py
  - tests/fgui/
  - scripts/fgui_minimal_closure.py
  - fguiproject/
  - artifacts/demo/06-fgui/
verification:
  - uv run pytest tests/fgui -q
  - uv run psd2ui fgui --out artifacts/demo --project fguiproject
  - python3 scripts/fgui_minimal_closure.py fguiproject
---

# 设计：FairyGUI 链路

## 上游引用

- FRD：`.mozi/work/artifacts/psd2ui/2026-09-10-psd2ui-fgui-frd.md` v2
- 切片标识：`psd2ui-fgui`（`depends_on: [psd2ui-core, psd2ui-classify, psd2ui-assets]`）

本设计在 v2 基础上增加三件事：主界面组件（D-5）、叶子内联与粒度收敛（D-6）、显示名命名（D-7）。v1–v2 的决策（schema 证据来源、单工程多包、元件映射、九宫格与分辨率）不变。

## 架构决策

### D-1 schema 来源以可复现证据为准，禁止凭名推断

不变。

### D-2 工程结构：单工程多包

不变。一个 PSD 一个包；`minimal` 包继续作为人工闭环样本。

### D-3 元件映射以组件类型为唯一依据

不变。

### D-4 九宫格与 750×1334 设计分辨率

不变。

### D-5 主界面组件是包内唯一入口

**问题（实测）**：包里 50 个 `<component>`，每个 PSD 节点一份，纯图片与纯文本的叶子也各占一份；组件之间只靠 `<component src=…>` 互相引用，**没有任何一个组件代表完整界面**。在编辑器里打开的是一堆碎片。

**决策**：以组件树的唯一屏幕根（classify 契约 2、7）为主界面组件，其 `<displayList>` **直接包含该根的全部直接子节点**。在编辑器里打开这一个组件即见完整界面，无需手工拼装。

- 主界面组件是包内**唯一** `exported="true"` 的资源（它是运行时要按名加载的那一个）。
- 主界面组件之外，每个组件根仍各有一份描述，供复用与继续加工。

**被否决的替代做法**：

1. **另外合成一个「总装」组件包住全部顶层引用**：会多出一个不含任何设计稿内容、只为拼装而存在的空壳组件，并让每个顶层节点被引用两次（一次在总装、一次在自己）。直接让屏幕根成为主界面组件更少一层。
2. **在包里另附一份「打开这个文件」的说明**：使用者仍要手工判断该打开哪一个，不满足「打开即见」。

### D-6 叶子内联为元件，描述数收敛到组件根数

**决策**：

- **组件根** = 类型不是 `image` / `label` 的节点（与 UGUI 同一判据）。本样本：12 个组件根 + 1 个屏幕根 = **13 份描述**（原 50 份）。
- 叶子（`image` / `label`）**不生成组件描述**，而是作为 display object（`image` / `text` 元件）**内联**在其**归属组件**的 `<displayList>` 中。
- **归属组件** `owner(n)` = `n` 的最近祖先（含自身）中第一个组件根。
- 内联节点的坐标相对**归属组件**计算（`bbox(node) - bbox(owner)`），而不是相对其直接父节点——否则嵌套内联会累积错误的偏移。本样本中叶子都是末端节点，两种算法结果一致；规则按一般情形定义，避免文档一复杂就错。

**被否决的替代做法**：

1. **叶子也生成描述，只是不导出**：仍是一堆碎片，违反 AC-11。
2. **把叶子塞进父级的 displayList 但坐标仍相对直接父节点**：在多层内联时坐标错位，且错误只在复杂文档上出现。

### D-7 名称：组件文件名用显示名，资源 id 保持节点 id

FairyGUI 的包描述把「资源 id」与「文件名」分开记录（`<component id="…" name="…"/> `），这是本版命名的依据：

- **资源 id 保持节点 id**（`n000017`）：`<component src="…">` 与 display object 的 `id` 引用的是 id，保持稳定就不必改动任何引用。
- **文件名改用显示名**（`Slider.xml`），包描述里 `name="Slider.xml"`。编辑器的工作区按文件名展示条目，这一处才是使用者看到的名称。
- **display object 的 `name` 属性**改用显示名，`id` 保持节点 id。

显示名由 classify 保证文档级唯一且字符集为 `[A-Za-z0-9_-]`（classify 契约 8、D-6），因此包内名称唯一、无需转义，也不会出现空格与点。

**被否决的替代做法**：

1. **连资源 id 一起改成显示名**：会让所有 `src` 引用失效，或迫使生成器在写引用时做一次 id↔名的全局替换——把「改名」变成「改结构」。
2. **只改 display object 的 name、不改文件名**：编辑器里看到的仍是 `n000017`。

## 接口 / 数据 / 行为契约

### 契约 1：CLI

(`uv run psd2ui fgui --out <dir> --project <dir>`) 不变。

### 契约 2：生成报告（`06-fgui/report.json`）

`components` 只列组件根描述。新增 `screen` 块：

```json
"screen": {
  "id": "screen",
  "name": "Screen",
  "component": "assets/demo/Screen.xml",
  "children": ["n000000", "n000001", "n000002", "…"]
}
```

- `children`：主界面组件 `<displayList>` 的直接子节点 id，**按 displayList 顺序**；与组件树根的直接子节点一一对应（AC-10）。
- `component`：相对项目根的路径（与 `components[].file` 同风格）。
- 主界面组件缺失时，`warnings` 记录，且 `screen` 仍如实列出预期路径（不伪造存在）。

### 契约 3：最小工程闭环脚本

`scripts/fgui_minimal_closure.py` 继续生成 `minimal` 包，但形状与新结构一致：单个屏幕组件 + 内联图片 + 内联按钮，文件名按显示名规则。该脚本是人工闭环的输入，其产物必须与主包同构，否则闭环验证的是另一套 schema。

### 契约 4：确定性

不变。命名来自组件树，displayList 顺序按节点 id 排序，输出走既有 `xmlwrite`。

### 契约 5：包描述与组件描述

- 包描述条目：`<component id="<节点 id>" name="<显示名>.xml" path="/" [exported="true"]/>`。
- 组件文件：`<package_dir>/<显示名>.xml`。
- 组件描述内的子项有两类：
  - 组件根子节点 → `<component id="<子节点 id>" name="<子显示名>" src="<子节点 id>" xy="…" size="…"/>`
  - 内联叶子 → 该节点的 display object（`<image …/>` / `<text …/>`），`id` 为其节点 id、`name` 为其显示名。
- 其余属性（`size`、`extension`、`overflow`、九宫格、`publish`）与 v2 相同。

### 契约 6：元件映射

不变（`elements.ELEMENTS`）。

### 契约 7：粒度与归属

```python
def component_root(node_type: str) -> bool: ...      # 类型不是 image/label
def owner_of(node_id: str, types, children) -> str: ...  # 最近组件根祖先（含自身）
```

- 不变量：每个叶子都恰好属于一个归属组件；每个组件根都恰好有一份描述；描述数 == 组件根数。

## 文件地图

| 文件 | 变更 | 职责 |
|---|---|---|
| `src/psd2ui/generate/fgui/package.py` | 修改 | `ComponentSpec` 携带显示名与归属；displayList 支持内联 display object；文件名用显示名；`ChildInstance` 增加 `name`（契约 5、7） |
| `src/psd2ui/generate/fgui/generator.py` | 修改 | 计算组件根、归属与内联；报告写 `screen` 块、`components` 收敛（契约 2、7） |
| `src/psd2ui/generate/fgui/elements.py` | 修改 | 新增 `COMPONENT_ROOT_TYPES`（除 image/label 外的全部类型），作为粒度判据的单一来源 |
| `src/psd2ui/generate/fgui/project.py` | 修改 | 若包内文件集合变化，清理不再产出的旧文件（如曾经的叶子描述） |
| `src/psd2ui/commands/fgui.py` | 修改 | 无结构变化；确认新报告字段随阶段报告落盘 |
| `scripts/fgui_minimal_closure.py` | 修改 | 样本包与新结构同构（契约 3） |
| `tests/fgui/test_components.py` | 修改 | 描述数 = 组件根数、叶子内联、归属与坐标 |
| `tests/fgui/test_screen.py` | 新增 | 主界面组件唯一、displayList 与树根直接子节点一一对应、导出标记唯一 |
| `tests/fgui/test_report.py` | 修改 | `screen` 块与 `components` 新形状 |
| `tests/fgui/test_closure.py` | 修改 | 样本包同构 |
| `fguiproject/` | 重建 | 13 份描述 + 主界面组件 |
| `artifacts/demo/06-fgui/` | 重建 | 报告与闭环记录（闭环记录中的人工结论不改写） |

## 执行边界

- `depends_on: [psd2ui-core, psd2ui-classify, psd2ui-assets]`（沿用既有依赖）
- `allowed_paths`：见 front matter。
- `verification`：见 front matter。

## 需求与验收映射

| 需求 | 验收 | 契约 | 路径 | 验证命令 |
|---|---|---|---|---|
| REQ-1 工程产出 | AC-1 | 5 | `project.py`、`package.py` | `pytest tests/fgui` |
| REQ-2 组件根描述 | AC-2 | 5、7 | `package.py`、`generator.py` | `test_components.py` |
| REQ-3 元件映射 | AC-3 | 6 | `elements.py` | `test_mapping.py` |
| REQ-4 九宫格标记 | AC-4 | 5 | `package.py` | `test_nineslice.py` |
| REQ-5 设计分辨率 | AC-5 | 5 | `project.py` | `test_project.py` |
| REQ-6、REQ-7 schema 闭环与留痕 | AC-6、AC-7 | 3 | `fgui_minimal_closure.py`、报告 | `python3 scripts/fgui_minimal_closure.py fguiproject` |
| REQ-8 生成留痕 | AC-8 | 2 | `generator.py` | `test_report.py` |
| REQ-9 确定性 | AC-9 | 4 | 全链路 | `scripts/check_determinism.py --full` |
| REQ-10 主界面组件 | AC-10 | 2、5 | `generator.py`、`package.py` | `test_screen.py` |
| REQ-11 叶子内联 | AC-11 | 5、7 | `package.py` | `test_components.py` |
| REQ-12 显示名命名 | AC-12 | 5、7 | `package.py` | `test_components.py` |

## 回归风险

| 风险 | 观察方式 |
|---|---|
| 文件名变化使编辑器内的引用或 `.objs/metas` 失配 | 人工闭环（AC-6）；包描述 `id` 未变，`src` 引用不受影响 |
| 叶子描述被删除后旧文件残留 | 契约 5 + `project.py` 的文件集合清理；`test_project.py` |
| 内联坐标相对归属组件计算有误 | `test_components.py` 断言每个内联 display object 的 `xy+size` 等于其 bbox 减归属组件 bbox |
| 主界面组件与树根直接子节点不一致 | `test_screen.py` + 验收切片的拼装结构项会解析实际 XML 复核 |
| `minimal` 样本与新结构不同构，闭环验证了另一套 schema | `test_closure.py` 断言样本包与主包同构 |
| 环闭记录中人工写下的 `verified` 被自动步骤覆盖 | `ensure_closure` 已保证「已存在则不覆写」；本版不变，`test_closure.py` 继续钉住 |
