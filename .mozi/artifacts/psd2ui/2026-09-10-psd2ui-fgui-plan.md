---
artifact_type: plan
feature_id: psd2ui-fgui
version: 4
status: derived
design: .mozi/work/artifacts/psd2ui/2026-09-10-psd2ui-fgui-design.md
design_version: 3
---

# 计划：FairyGUI 链路

## 任务单元序列

### T-01 粒度判据与归属计算

- **目标**：确定哪些节点生成描述、哪些内联，以及内联节点的归属组件（设计 D-6、契约 7）。
- **前置依赖**：无
- **范围**：`src/psd2ui/generate/fgui/elements.py`、`src/psd2ui/generate/fgui/generator.py`
- **做法**：`elements.py` 新增 `COMPONENT_ROOT_TYPES = frozenset(ELEMENTS) - {"image", "label"}` 与 `def is_component_root(node_type: str) -> bool`。`generator.py` 新增 `owner_of(node_id, types, parents) -> str`：沿 `parents` 向上（含自身）找第一个组件根；找不到时抛 `ValueError`（说明树没有根）。
- **完成定义 DoD**：样本上屏幕根为组件根；每个叶子都能算出归属组件；构造一棵根为叶子的树时抛错。
- **验证**：`uv run pytest tests/fgui/test_components.py -q -k "owner or component_root"`

### T-02 描述集合收敛与内联 display object

- **目标**：描述数 = 组件根数，叶子以元件内联（设计 D-6、契约 5、7 / FRD REQ-11 / AC-11）。
- **前置依赖**：T-01
- **范围**：`src/psd2ui/generate/fgui/generator.py`、`src/psd2ui/generate/fgui/package.py`
- **做法**：`component_specs` 只为组件根产出 `ComponentSpec`（含屏幕根）。`ComponentSpec` 增加 `name: str`（显示名）与 `inline: tuple[InlineDisplay, ...]`，`InlineDisplay` 记录 `(node_id, name, xy, size, element)`。构造时对每个叶子的归属组件追加内联项，`xy` 用 `bbox(node) - bbox(owner)`（相对**归属组件**，不是直接父节点），`element` 由 `display_elements` 已算出的 `ET.Element` 提供。`package.write_package` 写组件时：组件根子节点写 `<component …/>`（`ChildInstance` 增加 `name`），内联项按归属组件的局部顺序写入 `<displayList>`。
- **完成定义 DoD**：样本产出的 `.xml` 描述恰好 13 份；全部 38 个叶子都出现在某个组件的 `<displayList>` 中；任一内联 display object 的 `xy + size` 等于该叶子 bbox 减归属组件 bbox。
- **验证**：`uv run pytest tests/fgui/test_components.py -q`

### T-03 文件名改用显示名，资源 id 保持节点 id

- **目标**：编辑器里看到可读名称，且所有 `src` 引用不动（设计 D-7 / FRD REQ-12 / AC-12）。
- **前置依赖**：T-02
- **范围**：`src/psd2ui/generate/fgui/package.py`
- **做法**：组件文件写为 `<package_dir>/<显示名>.xml`；包描述条目 `<component id="<节点 id>" name="<显示名>.xml" …/>`；display object 的 `id` 保持节点 id、`name` 改为显示名；`<component src="…">` 继续用节点 id。显示名由组件树保证只含 `[A-Za-z0-9_-]`，无需转义或消歧。
- **完成定义 DoD**：包内存在 `Slider.xml` 一类的文件；`package.xml` 中 `id="n000017"` 的条目 `name="Slider.xml"`；`grep -c 'src="n000017"' demo/\*.xml` 的引用数不变（改名未触碰引用）。
- **验证**：`uv run pytest tests/fgui/test_components.py -q -k "name or package"`

### T-04 主界面组件与唯一导出

- **目标**：包内存在唯一打开即见完整界面的组件（设计 D-5 / FRD REQ-10 / AC-10）。
- **前置依赖**：T-02、T-03
- **范围**：`src/psd2ui/generate/fgui/generator.py`、`src/psd2ui/generate/fgui/package.py`
- **做法**：屏幕根的组件描述由「其全部直接子节点（组件根写 `<component src>`、叶子写内联 display object）」构成，即其 `<displayList>` 直接包含树的全部直接子节点。包描述中**只有屏幕根**带 `exported="true"`（`ComponentSpec.exported` 改为「该节点是屏幕根」）。
- **完成定义 DoD**：解析 `Screen.xml`，其 `<displayList>` 直接子项 id 序列与 `component-tree.json` 的 `root[0].children` 完全一致；`package.xml` 中 `exported="true"` 恰好 1 处。
- **验证**：`uv run pytest tests/fgui/test_screen.py -q`

### T-05 报告写 screen 块与收敛后的组件清单

- **目标**：报告如实描述入口与描述集合（设计契约 2 / FRD AC-8）。
- **前置依赖**：T-04
- **范围**：`src/psd2ui/generate/fgui/generator.py`
- **做法**：`components` 只列组件根描述（`file` 路径按显示名）。新增 `screen` 块：`{"id": 屏幕根 id, "name": 屏幕根显示名, "component": "<相对项目根路径>", "children": [displayList 直接子节点 id，按 displayList 顺序]}`。缺失时写入 `warnings` 且 `screen` 保留期望路径。
- **完成定义 DoD**：样本报告 `components` 为 13 条、`screen.children` 为 16 项且与树根直接子节点逐个相等、`screen.component` 指向 `Screen.xml`。
- **验证**：`uv run pytest tests/fgui/test_report.py -q`

### T-06 清理不再产出的旧描述文件

- **目标**：上一次运行遗留的叶子描述不残留（设计回归风险）。
- **前置依赖**：T-02
- **范围**：`src/psd2ui/generate/fgui/project.py` 或 `package.write_package`
- **做法**：沿用 `write_package` 已有的「整目录替换」语义——包目录本就每次从零重建（`shutil.rmtree` 后重建），因此只需确认该语义仍覆盖新文件集合；补一条测试断言：预置一个多余的 `n000099.xml` 后运行，该文件消失。
- **完成定义 DoD**：预置干扰文件后运行，干扰文件不存在于产物目录；其它包（如 `minimal`）未被波及。
- **验证**：`uv run pytest tests/fgui/test_project.py -q -k clean`

### T-07 最小闭环样本与新结构同构

- **目标**：人工闭环验证的是同一套 schema（设计契约 3）。
- **前置依赖**：T-04
- **范围**：`scripts/fgui_minimal_closure.py`
- **做法**：样本包改为同构形状：一个屏幕组件（`exported="true"`）+ 一个内联图片 display object + 一个内联按钮（`<component src>` 指向按钮组件）+ 按钮组件自身一份描述；文件名按显示名规则。
- **完成定义 DoD**：运行脚本后 `fguiproject/assets/minimal/` 含 `package.xml` 与 2 份 `.xml`；脚本退出码 0 并打印可打开的工程路径。
- **验证**：`python3 scripts/fgui_minimal_closure.py fguiproject`

### T-08 适配既有测试

- **目标**：既有断言随新结构更新。
- **前置依赖**：T-02、T-05、T-07
- **范围**：`tests/fgui/test_components.py`、`tests/fgui/test_report.py`、`tests/fgui/test_closure.py`、`tests/fgui/conftest.py`
- **做法**：断言描述数 = 组件根数（13）、叶子内联、归属坐标、显示名命名、`screen` 块形状、样本包同构；fixture 补屏幕根与 `name` 字段。`test_mapping.py` 与 `test_nineslice.py` 不动（映射与九宫格语义未变）。
- **完成定义 DoD**：`uv run pytest tests/fgui -q` 全绿。
- **验证**：`uv run pytest tests/fgui -q`

### T-09 重建工程、确定性与 Agent Note

- **目标**：规范路径产物与设计一致，且不覆盖人工闭环记录。
- **前置依赖**：T-06、T-08
- **范围**：`fguiproject/`、`artifacts/demo/06-fgui/`、`.mozi/knowledge/decisions/implemented/architecture/2026-09-10-psd2ui-fgui-schema.md`
- **做法**：`uv run psd2ui fgui --out artifacts/demo --project fguiproject` 重建；确认 `06-fgui/closure.json` 已存在时其内容（含人工 `verified`）不被覆写；跑闭环脚本；本阶段确定性以**阶段自身**的重复运行证明（`uv run pytest tests/fgui/test_determinism.py -q`），**不使用 `scripts/check_determinism.py --full`**——它在非 `--quick` 时重放目录中已存在的全部阶段，而本批并行执行时 `04-html`、`05-ugui` 仍是旧代码与陈旧产物，重放必然失配；`--full` 属于集成级统一验证；用 `mozi-agent-notes` 更新既有 FGUI 记录：新增「主界面组件唯一入口」「叶子内联与归属坐标」「文件名用显示名而资源 id 不变」三条决策与被否决替代做法。
- **完成定义 DoD**：生成与闭环脚本均退出码 0；`closure.json` 未被改写（比对 sha256）；本阶段连续两次运行产物逐字节相同（`tests/fgui/test_determinism.py` 通过）；Agent Note 校验输出 `valid`。
- **验证**：`uv run psd2ui fgui --out artifacts/demo --project fguiproject && python3 scripts/fgui_minimal_closure.py fguiproject && uv run pytest tests/fgui/test_determinism.py -q`
