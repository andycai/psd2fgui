---
artifact_type: plan
feature_id: psd2ui-classify
version: 5
status: derived
design: .mozi/work/artifacts/psd2ui/2026-09-10-psd2ui-classify-design.md
design_version: 5
---

# 计划：组件分类、双模式与拼装基准

## 任务单元序列

### T-01 新增屏幕根派生模块

- **目标**：把「多个顶层节点」收敛为唯一屏幕根（设计 D-5、契约 7）。
- **前置依赖**：无
- **范围**：新增 `src/psd2ui/classify/screen.py`
- **做法**：实现 `screen_id(ir)`：在 `ir.nodes` 的 key 集合里探测 `screen`、`screen_2`… 取首个未占用者。实现 `derive_screen_node(ir, node_id)` 返回 `IrNode(id=node_id, kind="canvas", bbox=(0, 0, canvas["width"], canvas["height"]), visible=True, opacity=255, children=tuple(ir.root))`。实现 `screen_verdict(node_id)` 返回固定 `Verdict(type="container", confidence=1.0, evidence=(Evidence("kind", "canvas", 1.0),), rule="screen-root", degraded=False)`。**无条件派生**（v5 修订）：不提供 `needs_screen` 之类的开关，`ir.root` 只有一项时同样派生，使「根边界恒等于画布」成为无例外的单一不变量。
- **完成定义 DoD**：对样本 IR，`screen_id` 返回 `"screen"`、根 `IrNode.bbox == (0, 0, 750, 1334)` 且 `children` 等于 `ir.root`（16 项）；人为构造一个 `screen` 已被占用的 IR 时 `screen_id` 返回 `"screen_2"`；构造 `ir.root` 长度为 1 的 IR 时仍派生根，且其 `bbox` 为画布。
- **验证**：`uv run pytest tests/classify/test_screen.py -q -k "derive or screen_id"`

### T-02 新增显示名派生模块

- **目标**：由图层名派生文档级唯一的可读标识（设计 D-6、契约 8）。
- **前置依赖**：无
- **范围**：新增 `src/psd2ui/classify/naming.py`
- **做法**：实现 `clean(name)`：用 `re.sub(r"[^A-Za-z0-9_-]", "_", name)`，再 `re.sub(r"_+", "_", ...)`，最后 `strip("_")`。实现 `display_names(ir, screen_id, types)`：候选顺序固定为 `(screen_id, *ir.order())`；屏幕根固定用 `"Screen"`；其余取 `clean(ir.name_of(node_id)) or types[node_id]`；维护 `used: set[str]`，候选被占用时依次尝试 `f"{base}_{n}"`（`n` 从 2 递增直至未占用），命中后写入 `used`。函数为纯函数，不读全局状态。
- **完成定义 DoD**：`clean("ref VbarBG.vbarbg") == "ref_VbarBG_vbarbg"`、`clean("Mark.img.mark") == "Mark_img_mark"`、`clean("请输入") == ""`；对样本 IR 调用后返回值覆盖屏幕根与全部 50 个节点、全部非空、整表唯一，且对重名两份实例分别得到 `ToggleLabel_label` 与 `ToggleLabel_label_2`。
- **验证**：`uv run pytest tests/classify/test_naming.py -q`

### T-03 组件树携带派生节点与显示名

- **目标**：组件树从森林变为单根树，并携带 `name` / `layer` / `derived`（设计契约 2）。
- **前置依赖**：T-01、T-02
- **范围**：`src/psd2ui/classify/base.py`
- **做法**：`COMPONENT_TREE_SCHEMA` 改为 `"psd2ui.component-tree/2"`。`ComponentTree` 增加 `derived_ids: tuple[str, ...] = ()`。`build_tree` 签名扩展为 `build_tree(ir, mode, verdicts, threshold, *, screen=None, names=None)`：`screen` 为 `(IrNode, Verdict) | None`，`names` 为 `Mapping[str, str]`。构造 `nodes` 时先写入屏幕根条目（`name="Screen"`、`layer=""`、`derived=True`）再写 IR 节点（`name=names[node_id]`、`layer=ir.name_of(node_id)`、`derived=False`）；`root` 为 `(screen_id,)`（无派生时仍取 `list(ir.root)`）；`verdicts` 只含 IR 节点。
- **完成定义 DoD**：对样本调用后 `tree.root == ("screen",)`、`len(tree.nodes) == 51`、`tree.order()[0] == "screen"`、`tree.order()[1:] == ir.order()`；每个 IR 节点的 `bbox` 与 `children` 与 `ir.nodes` 逐项相等。
- **验证**：`uv run pytest tests/classify/test_contract.py -q`

### T-04 结构校验接受派生节点并断言名字

- **目标**：`validate_tree` 覆盖新结构（设计契约 9）。
- **前置依赖**：T-03
- **范围**：`src/psd2ui/classify/base.py`
- **做法**：`validate_tree(tree, expected_order, expected_nodes=None, derived=())`：把 `derived` 从 `expected_nodes` 的比对集合中排除，但要求派生节点可达、`type == "container"`、`evidence` 非空；断言 `tree.order() == list(derived) + list(expected_order)`。新增断言：每个节点的 `name` 为非空字符串；`len({node["name"] for node in tree.nodes.values()}) == len(tree.nodes)`（文档级唯一）。新增断言：`len(tree.root) == 1`。
- **完成定义 DoD**：样本树校验通过；人为在树里手改一个重复 `name`、或把屏幕根从 `children` 中摘掉时，`validate_tree` 各自抛出带节点名的 `ValueError`。
- **验证**：`uv run pytest tests/classify/test_contract.py -q -k validate`

### T-05 报告写出新字段并递增 schema

- **目标**：产物落盘 id↔显示名↔图层名映射（设计契约 2、FRD AC-11）。
- **前置依赖**：T-03
- **范围**：`src/psd2ui/classify/report.py`
- **做法**：`_node_record` 增加 `name` / `layer` / `derived` 三键（保持在 `bbox` 之后、`evidence` 之前的位置，字段顺序固定）。`tree_payload` 的 `schema` 取 `COMPONENT_TREE_SCHEMA`（已为 `/2`），`root` 写 `list(tree.root)`。`classification_payload` 与 `unknown_payload` 不变（派生节点无判定）。
- **完成定义 DoD**：`artifacts/demo/02-classify/component-tree.json` 的 `schema` 为 `psd2ui.component-tree/2`、`root` 长度为 1、`nodes.screen.derived` 为 `true`、`nodes["n000017"].layer` 为 `"Slider.sld"` 一类的原始名、`classification.json` 的 `nodes` 不含 `screen`。
- **验证**：`uv run pytest tests/classify/test_report.py -q`

### T-06 分类命令接线派生与命名

- **目标**：`classify` 子命令产出新结构的组件树（设计契约 2、7、8）。
- **前置依赖**：T-03、T-05
- **范围**：`src/psd2ui/commands/classify.py`
- **做法**：在 `classifier.classify(...)` 的**结果之上**完成派生：先取 `types = {node_id: tree.nodes[node_id]["type"] for node_id in tree.order()}`，再 `sid = screen.screen_id(ir)`、`names = naming.display_names(ir, sid, types)`，然后**无条件**构造 `(IrNode, Verdict)` 并重建树（`build_tree(ir, mode, verdicts, threshold, screen=(node, verdict), names=names)`）。派生必须发生在分类之后，因此 `ir.names` 只用于显示名、不进入判定。校验调用为 `validate_tree(tree, ir.order(), set(ir.nodes), derived=(sid,) if screen_node else ())`，其中 `sid` 是本次实际选中的屏幕根 id（可能是 `screen_2`，不得硬编码字面量）。
- **完成定义 DoD**：`uv run psd2ui classify --out artifacts/demo --mode suffix` 与 `--mode auto` 均退出码 0；两次产物的 `root`、`type`、`children`、`bbox` 完全一致（显示名按各自模式不同，属预期）。
- **验证**：`uv run psd2ui classify --out artifacts/demo --mode suffix && uv run psd2ui classify --out artifacts/demo --mode auto`

### T-07 屏幕根与显示名单测

- **目标**：把派生行为钉进测试（FRD AC-9、AC-10、AC-12）。
- **前置依赖**：T-01、T-02、T-03
- **范围**：新增 `tests/classify/test_screen.py`、`tests/classify/test_naming.py`
- **做法**：`test_screen.py` 覆盖：样本树 `root` 长度为 1 且该节点 `bbox` 等于画布；原 16 个顶层节点是其直接子节点；全部 50 个 IR 节点的绝对 `bbox` 与 `children` 与 `ir.nodes` 逐项相等（派生根不得移动任何节点）；`ir.root` 长度为 1 的合成 IR **同样派生根**，且根 `bbox` 仍为画布（v5 设计契约 7 的「无条件派生」，与旧版「恰好一个时不新增」相反）。`test_naming.py` 覆盖：`clean` 的四条规则（空格、点、合并下划线、全不安全字符得空串）；空名回退为类型名；同层同名与跨层同名都触发 `_2` 消解；同一输入两次调用结果相同；返回值文档级唯一且非空。
- **完成定义 DoD**：两个文件全部用例通过；把 `display_names` 的 `used` 集合改成局部于单层时，跨层重名用例失败。
- **验证**：`uv run pytest tests/classify/test_screen.py tests/classify/test_naming.py -q`

### T-08 适配既有契约测试与黄金判据

- **目标**：既有断言随结构变化更新，且黄金判据不被新字段误伤（设计契约 6）。
- **前置依赖**：T-07
- **范围**：`tests/classify/test_golden.py`、`tests/classify/test_report.py`、`scripts/check_golden.py`
- **做法**：`check_golden.py` 的 `COMPARED_FIELDS` 保持 `("type", "children", "bbox")`，在模块 docstring 中写明 `name` / `layer` / `derived` **刻意不比较**（两模式的显示名必然不同），并把 `root` 比较从「列表相等」保留为现状（两侧都是 `("screen",)`）。`test_golden.py` 增加一条断言：把两份树的 `name` 全部置为相同字符串后比较结果不变，证明新字段不参与判定。`test_report.py` 断言 schema `/2`、三个新键存在、`classification.json` 不含派生根。
- **完成定义 DoD**：`uv run python scripts/check_golden.py artifacts/demo` 输出 `golden check: 一致`；`uv run pytest tests/classify -q` 全绿。
- **验证**：`uv run pytest tests/classify -q && uv run python scripts/check_golden.py artifacts/demo`

### T-09 重建产物并确认确定性

- **目标**：规范路径上的 `02-classify` 产物与设计一致且可复现。
- **前置依赖**：T-06、T-08
- **范围**：`artifacts/demo/02-classify/`、新增 `tests/classify/test_determinism.py`
- **做法**：按默认调用重建（`uv run psd2ui classify --out artifacts/demo`，即 `--mode auto`），检查三份产物。新增 `tests/classify/test_determinism.py`：把 `01-parse` 复制进两个临时目录，各跑一次 `run_classify`，逐字节比对两个 `02-classify/` 目录与 `manifest.json`。**不复用 `scripts/check_determinism.py`**——它非 `--quick` 时重放目录中已存在的全部阶段，在只有本阶段完成的时点会因下游产物陈旧而必然失配。
- **完成定义 DoD**：三份产物齐备；`test_determinism.py` 通过（两次运行的 `02-classify/` 与 `manifest.json` 逐字节相同）；把显示名消歧顺序改成依赖 `set` 迭代时会失败。
- **验证**：`uv run psd2ui classify --out artifacts/demo && uv run pytest tests/classify/test_determinism.py -q`

### T-10 记录 Agent Note

- **目标**：把本次结构决策沉淀为 Agent Note（AGENTS.md 约定）。
- **前置依赖**：T-09
- **范围**：`.mozi/knowledge/decisions/implemented/architecture/2026-09-10-psd2ui-parse-kernel.md`（更新现有解析内核/分类记录）或同目录新增分类基准记录
- **做法**：用 `mozi-agent-notes` 记录：屏幕根为何写在组件树而不是旁路文件、显示名为何在分类阶段派生、唯一性为何取文档级、被否决的三个替代做法。
- **完成定义 DoD**：`python3 .agents/skills/mozi-agent-notes/scripts/validate_agent_notes.py` 输出 `valid: .mozi/knowledge`。
- **验证**：`python3 .agents/skills/mozi-agent-notes/scripts/validate_agent_notes.py`
