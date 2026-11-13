---
artifact_type: design
feature_id: psd2ui-classify
version: 5
status: approved
approved_at: 2026-09-11T16:55:00+08:00
frd: .mozi/work/artifacts/psd2ui/2026-09-10-psd2ui-classify-frd.md
frd_version: 2
depends_on: [psd2ui-core]
allowed_paths:
  - src/psd2ui/classify/
  - src/psd2ui/rules/component_rules.json
  - src/psd2ui/commands/classify.py
  - tests/classify/
  - scripts/check_golden.py
  - artifacts/demo/02-classify/
verification:
  - uv run pytest tests/classify -q
  - uv run psd2ui classify --out artifacts/demo --mode suffix
  - uv run psd2ui classify --out artifacts/demo --mode auto
  - uv run psd2ui classify --out artifacts/demo --mode auto --scramble-names
  - uv run python scripts/check_golden.py artifacts/demo
---

# 设计：组件分类、双模式与拼装基准

## 上游引用

- FRD：`.mozi/work/artifacts/psd2ui/2026-09-10-psd2ui-classify-frd.md` v2
- 切片标识：`psd2ui-classify`（`depends_on: [psd2ui-core]`）

本设计在 v3 基础上只增加一件事：把「可拼装」与「可读」所需的基准数据放进组件树本身。v1–v3 的决策（D-1 至 D-4）不变，继续有效。

## 架构决策

### D-1 分类器是可替换的纯函数，输入 IR 输出统一组件树

不变。模式分叉只发生在分类器实现内部，`build_tree` 与全部下游看到的都是同一 schema。

### D-2 自动模式默认屏蔽名称，并用黄金判据钉死

不变。`Ir.blank_names()` / `Ir.scrambled()` 仍以「数据里根本没有名字」而不是「代码承诺不看名字」来保证 AC-8。

**本版补充一条边界**：显示名派生（D-6）读的是 `ir.names`，因此它属于**标注通路**，绝不允许回流成判定特征。判定特征仍只有 `DECISION_FEATURES`；显示名不在其中，`measure()` 的 `name_hint` 继续只被后缀分类器使用。

### D-3 规则以结构签名数据文件承载

不变。

### D-4 判不准就降级，不猜

不变。

### D-5 组件树是唯一的拼装基准：派生屏幕根写入组件树

**问题**：样本解析结果的顶层是 16 个并列节点，组件树因此是一片**森林**。三端各自把「顶层节点」当成一个屏幕，于是 UGUI 生成 16 份各自带画布缩放的 prefab、FairyGUI 生成 50 份互相引用的组件，没有任何产物能代表一块完整界面。

**决策**：在组件树里派生**唯一屏幕根**，覆盖整块画布，原先的顶层节点成为它的直接子节点。树从森林变成单根树。

- 根 id 由 `screen_id(ir)` 产生：取 `screen`、`screen_2`、`screen_3`… 中第一个不在 `ir.nodes` 里的标识，保证不与被解析出的节点冲突。
- 根记录：`type: "container"`、`bbox: [0, 0, canvas.width, canvas.height]`、`children = list(ir.root)`、`derived: true`，证据为 `{"feature": "kind", "value": "canvas"}`。
- `tree.root` 变为单元素序列 `(screen_id,)`。
- 派生根**不改变任何原有节点的坐标或父子关系**（AC-9 的反例正是这一点）。

**被否决的替代做法**：

1. **另开 `screen.json` 旁路文件**。落选原因是三个生成器都要各自读第二份输入、各自拼一次同一棵树；一旦某个生成器漏拼或拼错，产物之间就不再可比。拼装基准的权威只有一处才可验证。
2. **把组件树交给生成器各自补根**。落选原因同上，且会让拼接规则出现三份实现——本项目的既定约束就是「生成器只消费 IR」。
3. **直接把覆盖全画布的背景图层（`n000000`）提升为根**。落选原因是它是个 `image` 节点：提升会改变它自己的类型与语义，且「顶层恰好有一个与画布等大的图层」只是本样本的巧合，不是可依赖的结构事实。

### D-6 显示名在分类阶段派生，且文档级唯一

**问题**：产物里全是 `n000017`、`r000001`，在编辑器里无法定位「哪个是滑块」。

**决策**：显示名在**分类阶段**派生一次，写入组件树；三个生成器只读不算。

派生规则（`classify/naming.py`）：

1. 取原始图层名（`ir.names[node_id]`）。
2. 清洗：把 `[^A-Za-z0-9_-]` 的每个字符替换为 `_`，合并连续 `_`，去掉首尾 `_`。结果保证可安全用作文件名、资源名与对象名（不含空格、点、路径分隔符）。
3. 清洗结果为空（原名缺失、或全是不安全字符）时回退为 `<type>`；`<type>` 再冲突时由第 4 步消解。
4. **唯一性**：按 `(屏幕根, ir.order())` 的顺序遍历，已被占用的名字追加 `_2`、`_3`…（追加后的候选若仍被占用则继续递增），直到未占用为止。
5. 屏幕根的显示名固定为 `Screen`（它没有对应图层）。

**唯一性范围取文档级而非仅同层**：FRD AC-10 只要求「同一父节点下唯一」，但三端都要把显示名用作**资源名**（Unity prefab 文件名、FairyGUI 包内组件名），而资源名的作用域是整个文档/包。把唯一性一次做到文档级，三个生成器就都不需要各自发明消歧后缀；这是比 AC-10 更强的保证，不违反它。

样本核对：50 个图层名里有 5 组重名（`ButtonTxt`、`ref VbarBG.vbarbg`、`ToggleBg.bg`、`Mark.img.mark`、`ToggleLabel.label`），每组的两份实例父节点都不相同，因此文档级唯一与同层唯一在本样本上结果一致；规则对两者都成立。

**被否决的替代做法**：

1. **各生成器自行从 `01-parse/layers.json` 取名**。落选原因是清洗与消歧会被实现三遍，三端可能给出不同名字，而「三端一致」正是本版要修的东西。
2. **保留后缀词表剥离**（如 `BlueBt.btn` → `BlueBt`）。落选原因是它让显示名依赖后缀词表，而词表是分类规则的一部分；显示名一旦依赖规则，自动模式与后缀模式就会给出不同名字，把「标注」混进了「判定」。清洗规则保持与词表无关。
3. **显示名用原始图层名原样**。落选原因是 `ref VbarBG.vbarbg` 含空格、`Mark.img.mark` 含点，直接做文件名会在 Unity 与 FairyGUI 两侧产生不确定的转义行为。

## 接口 / 数据 / 行为契约

### 契约 1：分类器接口

不变。`Classifier.classify(ir: Ir, options: ClassifyOptions) -> ComponentTree`。

### 契约 2：统一组件树（`02-classify/component-tree.json`）

schema 递增为 `psd2ui.component-tree/2`，结构变化有三处：

```json
{
  "schema": "psd2ui.component-tree/2",
  "mode": "auto",
  "canvas": {"width": 750, "height": 1334, "scale": 2},
  "root": ["screen"],
  "nodes": {
    "screen": {
      "type": "container",
      "confidence": 1.0,
      "evidence": [{"feature": "kind", "value": "canvas", "weight": 1.0}],
      "degraded": false,
      "bbox": [0, 0, 750, 1334],
      "children": ["n000000", "n000001"],
      "name": "Screen",
      "layer": "",
      "derived": true
    },
    "n000004": {
      "type": "image",
      "confidence": 1.0,
      "evidence": [{"feature": "name_hint", "value": ".img", "weight": 1.0}],
      "degraded": false,
      "bbox": [270, 3, 451, 54],
      "children": [],
      "name": "BlackBt_img",
      "layer": "BlackBt.img",
      "derived": false
    }
  }
}
```

- `root`：**单元素**数组。读取方不得再假设它是多元素。
- `name`：显示名，非空、文档级唯一（D-6）。
- `layer`：原始图层名；派生节点为空字符串。`name` + `layer` 合起来就是 AC-11 要求的 id↔显示名↔图层名映射，因此不另开映射文件。
- `derived`：是否为派生节点（当前只有屏幕根为 `true`）。
- 其余字段与 v1 一致。

### 契约 3：未识别清单（`02-classify/unknown-components.json`）

不变。派生节点不产生判定，也不进入该清单。

### 契约 4：分类报告（`02-classify/classification.json`）

不变。`nodes` 仍只覆盖**有判定的节点**（即 IR 节点）；派生屏幕根不在其中，因为它不是一个判定结果。

### 契约 5：规则文件 schema

不变。

### 契约 6：黄金判据入口

不变（`scripts/check_golden.py` 比较 `type` / `children` / `bbox` 与 `root`）。本版新增的 `name` 与 `derived` 字段**不参与比较**：两种模式下显示名必然不同（一个来自真实图层名、一个来自乱码名），把它们纳入比较会让判据永远失败。屏幕根的 id 与内容在两种模式下相同，因此 `root` 的比较依旧成立。

### 契约 7：屏幕根派生

```python
def screen_id(ir: Ir) -> str: ...          # "screen", "screen_2", ... 取首个未占用
def derive_screen(ir: Ir) -> IrNode: ...   # bbox 取 canvas，children 取 ir.root
```

- **始终派生屏幕根，无例外**（v5 修订）。早期写法是「`ir.root` 恰好一个时不新增节点」，但那会让根节点的边界等于那个图层的大小而非画布，与 FRD AC-9「根边界覆盖整块画布」在**其它文档**上冲突；改为无条件派生后，不变量只剩一条：根边界恒等于画布，且解析出的每个顶层节点都是它的直接子节点。本样本 `ir.root` 有 16 项，两种写法结果相同。
- 派生后不变量：`tree.root` 长度恒为 1；根节点的 `bbox` 恒为 `[0, 0, canvas.width, canvas.height]`；全部 IR 节点都是根的直接或间接子节点，且每个 IR 节点的 `bbox` 与 `children` 与解析结果逐字节一致。

### 契约 8：显示名派生

```python
def display_names(ir: Ir, screen_id: str, types: Mapping[str, str]) -> dict[str, str]: ...
```

- 输入：IR、屏幕根 id、每个节点的类型（用于名字缺失时回退）。
- 输出：`{node_id: display_name}`，覆盖屏幕根与全部 IR 节点。
- 纯函数：同一输入必得同一输出；遍历顺序固定为 `(screen_id, *ir.order())`。

### 契约 9：结构校验（`validate_tree`）

签名扩展为 `validate_tree(tree, expected_order, expected_nodes=None, derived=())`：

- 派生节点从 `expected_order` / `expected_nodes` 中排除，但必须可达、必须有非空证据、必须是 `container`。
- `tree.order()` 必须等于 `derived + expected_order`（派生根在最前，其余顺序不变）。
- 新增两条断言：每个节点都有非空 `name`；`name` 在整棵树内唯一。

## 文件地图

| 文件 | 变更 | 职责 |
|---|---|---|
| `src/psd2ui/classify/naming.py` | 新增 | 显示名清洗、回退与文档级消歧（契约 8） |
| `src/psd2ui/classify/screen.py` | 新增 | 屏幕根 id 选择、bbox/children 与证据构造（契约 7） |
| `src/psd2ui/classify/base.py` | 修改 | `ComponentTree` 携带派生根；`build_tree` 组合派生节点与显示名；`validate_tree` 接受派生节点并断言名字（契约 2、9） |
| `src/psd2ui/classify/report.py` | 修改 | 写出 `name` / `layer` / `derived`，schema 递增为 `/2` |
| `src/psd2ui/commands/classify.py` | 修改 | 调用派生与命名，把两者交给 `build_tree` |
| `tests/classify/test_screen.py` | 新增 | 屏幕根唯一性、覆盖画布、坐标不变、恰好一个顶层时不新增节点 |
| `tests/classify/test_naming.py` | 新增 | 清洗规则、空名回退、文档级消歧、确定性 |
| `tests/classify/test_report.py` | 修改 | 断言新字段与 schema `/2` |
| `tests/classify/test_contract.py` | 修改 | `validate_tree` 的派生节点与名字断言 |
| `tests/classify/test_golden.py` | 修改 | 断言显示名不参与黄金判据比较 |
| `scripts/check_golden.py` | 修改 | 明确声明不比较新增字段（若已隐含则仅补注释） |
| `artifacts/demo/02-classify/` | 重建 | 三份产物的新内容 |

## 执行边界

- `depends_on: [psd2ui-core]`（沿用既有依赖；core 本版不变）
- `allowed_paths`：见 front matter。**不含**三个生成器的任何路径，也不含 `src/psd2ui/manifest.py`。
- `verification`：见 front matter。

## 需求与验收映射

| 需求 | 验收 | 契约 | 路径 | 验证命令 |
|---|---|---|---|---|
| REQ-1~REQ-8 | AC-1~AC-8 | 1、3、4、5、6 | `classify/base.py` 等 | `pytest tests/classify` |
| REQ-9 唯一屏幕根 | AC-9 | 2、7、9 | `classify/screen.py`、`base.py` | `pytest tests/classify/test_screen.py` |
| REQ-10 节点显示名 | AC-10 | 2、8、9 | `classify/naming.py` | `pytest tests/classify/test_naming.py` |
| REQ-11 名称映射留痕 | AC-11 | 2 | `classify/report.py` | `pytest tests/classify/test_report.py` |
| REQ-12 基准单一权威 | AC-9~AC-12 | 2、7、8 | 同上；三端只读 | `check_golden.py` + 下游切片 |
| 双模式一致 | AC-3、AC-8 | 6 | `scripts/check_golden.py` | `python scripts/check_golden.py artifacts/demo` |

## 回归风险

| 风险 | 观察方式 |
|---|---|
| 组件树 schema 变化使 `render_check.mjs`、UGUI/FGUI 生成器读到旧结构 | 三个下游切片的测试与验收命令；schema 已递增为 `/2`，旧消费者会显式失败而不是静默错读 |
| 派生根改变 HTML 的 DOM 层级（多一层包裹） | `node tests/html/render_check.mjs html/demo`：几何断言按 `data-node` 逐节点比对，多一层包裹不应产生偏差 |
| 显示名消歧顺序不稳定 | AC-12：同输入两次分类产物逐字节相同；`scripts/check_determinism.py` |
| 黄金判据因新增字段误报 | 契约 6 明确 `name`/`derived` 不参与比较；`check_golden.py` 实际运行 |
| 派生根被误当作真实图层写进下游产物 | `derived` 标记 + 各端报告中的派生件标注（html AC-13） |
