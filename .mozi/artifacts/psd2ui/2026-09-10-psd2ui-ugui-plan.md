---
artifact_type: plan
feature_id: psd2ui-ugui
version: 4
status: derived
design: .mozi/work/artifacts/psd2ui/2026-09-10-psd2ui-ugui-design.md
design_version: 3
---

# 计划：UGUI 链路

## 任务单元序列

### T-01 粒度判据与接线越界检查

- **目标**：把「哪些节点生成 prefab」变成单一数据来源，并确保接线不跨 prefab 边界（设计 D-8）。
- **前置依赖**：无
- **范围**：`src/psd2ui/generate/ugui/mapping.py`、`src/psd2ui/generate/ugui/build_plan.py`
- **做法**：`mapping.py` 新增 `COMPONENT_ROOT_TYPES = frozenset(COMPONENT_MAP) - {"image", "label"}` 与 `def is_component_root(node_type: str) -> bool`。`build_plan.py` 在装配节点前，对每个节点的每个 `mapping.WIRING_KEYS`（除 `fontAsset`）目标断言：目标节点要么是叶子（`not is_component_root(types[target])`）、要么是自身；越界时抛 `ValueError`，消息含源节点 id、角色与目标 id。
- **完成定义 DoD**：样本计划构建通过（实测所有接线目标均为叶子或自身）；构造一个把 `fillRect` 指向组件根节点的合成 IR 时抛错。
- **验证**：`uv run pytest tests/ugui/test_plan.py -q -k "component_root or wiring"`

### T-02 计划携带显示名、组件根标记与场景路径

- **目标**：`build-plan.json` 上升为 schema `/2`，把 Unity 需要的一切说清（设计契约 2）。
- **前置依赖**：T-01
- **范围**：`src/psd2ui/generate/ugui/build_plan.py`
- **做法**：`SCHEMA` 改为 `"psd2ui.ugui-build-plan/2"`。`PlanNode` 增加 `name: str` 与 `component_root: bool`，`to_json` 输出两键（`name` 紧随 `id`，`component_root` 紧随 `is_root`）。从 `02-classify/component-tree.json` 的节点记录读取 `name`。`is_root` 现在取自 `parent is None`，与组件树的唯一根一致。`BuildPlan.to_json` 增加顶层 `"scene": {"directory": f"{ASSET_ROOT}/{name}/Scenes", "file": f"{screen_display_name}.unity"}`，其中屏幕显示名取自屏幕根节点的 `name`。
- **完成定义 DoD**：样本 `build-plan.json` 中 `is_root` 为 `true` 的节点恰好 1 个（`screen`）；`component_root` 为 `true` 的恰好 13 个；全部 `name` 非空且互不相同；`scene.file` 为 `Screen.unity`。
- **验证**：`uv run pytest tests/ugui/test_plan.py -q`

### T-03 计划确定 prefab 集合与保存顺序

- **目标**：给出确定性的保存顺序，保证父 prefab 构建时子 prefab 已存在（设计 D-8）。
- **前置依赖**：T-02
- **范围**：`src/psd2ui/generate/ugui/build_plan.py`
- **做法**：新增 `BuildPlan.prefab_nodes() -> tuple[PlanNode, ...]`：只取 `component_root` 为真的节点，按「深度从深到浅、同深度按 id」排序返回（深度以到屏幕根的层数计，屏幕根最后）。排序键为 `(-depth, id)`。
- **完成定义 DoD**：对样本，`prefab_nodes()` 返回 13 项，最后一项是屏幕根；任何一项的子组件根都排在它之前；两次调用顺序相同。
- **验证**：`uv run pytest tests/ugui/test_plan.py -q -k "prefab_nodes or order"`

### T-04 C# 构建器：嵌套实例、叶子内联、显示名

- **目标**：按计划产出内联叶子与嵌套子 prefab 的层级（设计 D-8、D-9）。
- **前置依赖**：T-03
- **范围**：`src/psd2ui/templates/ugui/Psd2UiBuilder.cs.j2`
- **做法**：`Psd2UiNode` 增加 `public string name;` 与 `public bool component_root;`。`Run` 的循环改为遍历 `plan.nodes` 中 `component_root` 为真的节点，顺序与计划一致（计划已排好，C# 侧按数组顺序处理即可）。`BuildSubtree` 改为：叶子直接 `new GameObject(node.name)` 内联；组件根后代用 `PrefabUtility.InstantiatePrefab(AssetDatabase.LoadAssetAtPath<GameObject>(childPrefabPath))` 实例化并 `SetParent(..., false)`。`GameObject` 名一律用 `node.name`。prefab 路径用 `plan.asset_root + "/" + plan.name + "/Prefabs/" + node.name + ".prefab"`。
- **完成定义 DoD**：生成的 `Psd2UiBuilder.cs` 中不再残留 `@REFERENCE_WIDTH@` 一类占位符；工程被 Unity 编译通过（由 `unity_import_check.sh` 的无 `error CS` 判定）；首次生成后 `Prefabs/` 下的文件名与根 `GameObject` 名均为显示名（如 `Slider.prefab`）。
- **验证**：`bash scripts/unity_import_check.sh unityproject`

### T-05 C# 构建器：场景创建与差集清理

- **目标**：产出可打开即见完整界面的场景，并清掉旧运行的碎片 prefab（设计 D-7、契约 7）。
- **前置依赖**：T-04
- **范围**：`src/psd2ui/templates/ugui/Psd2UiBuilder.cs.j2`
- **做法**：全部 prefab 保存后：`EnsureFolder(sceneDir)`；`var scene = EditorSceneManager.NewScene(NewSceneSetup.DefaultGameObjects, NewSceneMode.Single)`；用场景的根 prefab 路径调用 `PrefabUtility.InstantiatePrefab` 并置于场景；`EditorSceneManager.SaveScene(scene, scenePath)`。差集清理：`Prefabs` 与 `Scenes` 目录中不在本次期望集合内的 `.prefab` / `.unity` 文件调用 `AssetDatabase.DeleteAsset`（同时删除其 `.meta`），并在结果 `warnings` 中记录删除项。
- **完成定义 DoD**：`unityproject/Assets/PSD2UI/demo/Scenes/Screen.unity` 存在；`Prefabs/` 下恰好 13 个 `.prefab`（旧运行遗留的叶子 prefab 已删除）；`unity_import_check.sh` 退出码 0。
- **验证**：`bash scripts/unity_import_check.sh unityproject && ls unityproject/Assets/PSD2UI/demo/Prefabs/*.prefab | wc -l`

### T-06 报告写 screen 块与收敛后的 prefab 集合

- **目标**：报告如实描述入口与产物（设计契约 4 / FRD AC-8、AC-9）。
- **前置依赖**：T-03
- **范围**：`src/psd2ui/generate/ugui/generator.py`
- **做法**：`assemble_report` 的 prefab 盘点改为遍历 `plan.prefab_nodes()`（文件名用 `node.name`）；新增 `screen` 块：`{"prefab": f"{label}/{prefab_path}", "scene": f"{label}/{scene_path}", "nodes": [屏幕根可达的全部节点 id，按计划顺序]}`。文件缺失时把缺失写进 `warnings`，`screen` 中仍如实保留期望路径。`nodes` 一律取自 `plan`，不扫描文件系统。
- **完成定义 DoD**：样本报告 `prefabs` 为 13 条、`screen.nodes` 为 51 项且首项为屏幕根、`screen.scene` 路径与磁盘文件一致；人为删除场景文件后 `warnings` 出现对应条目。
- **验证**：`uv run pytest tests/ugui/test_report.py tests/ugui/test_screen.py -q`

### T-07 适配既有计划/报告/模板测试

- **目标**：既有断言随新结构更新。
- **前置依赖**：T-02、T-06
- **范围**：`tests/ugui/test_plan.py`、`tests/ugui/test_report.py`、`tests/ugui/test_builder_template.py`、`tests/ugui/conftest.py`
- **做法**：断言 schema `/2`、`name`、`component_root`、`scene` 字段、`prefab_nodes()` 数量与顺序；模板测试断言含 `InstantiatePrefab`、`NewScene`、`SaveScene`、以 `node.name` 命名与差集清理；fixture 的组件树补上屏幕根与 `name` 字段。
- **完成定义 DoD**：`uv run pytest tests/ugui -q` 全绿；把 `component_root` 判据改回「全部节点」时相关数量断言失败。
- **验证**：`uv run pytest tests/ugui -q`

### T-08 重建工程与产物

- **目标**：规范路径上的 Unity 工程与阶段产物与设计一致。
- **前置依赖**：T-05、T-06、T-07
- **范围**：`unityproject/`、`artifacts/demo/05-ugui/`
- **做法**：`uv run psd2ui ugui --out artifacts/demo --project unityproject` 重建；随后跑导入校验。
- **完成定义 DoD**：命令退出码 0；`Prefabs/` 13 个 prefab；`Scenes/Screen.unity` 存在；`unity_import_check.sh` 输出 `ok` 且日志无编译错误与异常。
- **验证**：`uv run psd2ui ugui --out artifacts/demo --project unityproject && bash scripts/unity_import_check.sh unityproject`

### T-09 确定性核对与 Agent Note

- **目标**：重复运行逐字节相同，决策留痕。
- **前置依赖**：T-08
- **范围**：`artifacts/demo/05-ugui/`、`.mozi/knowledge/decisions/implemented/architecture/2026-09-10-psd2ui-ugui-generation.md`
- **做法**：本阶段的确定性以**阶段自身**的重复运行证明（`uv run pytest tests/ugui/test_determinism.py -q`，含计划/报告与 prefab/scene 的两层比对）。**不使用 `scripts/check_determinism.py --full`**：该脚本非 `--quick` 时会重放目录中**已存在的全部阶段**，而在本批并行执行时 `04-html` 与 `06-fgui` 仍是尚未适配新 schema 的旧代码与陈旧产物，重放必然失配——`--full` 属于集成级统一验证，不放在本单元。用 `mozi-agent-notes` 更新既有 UGUI 记录：新增「唯一入口＝根 prefab + 场景」「粒度收敛到组件根」「显示名命名」「接线不跨 prefab 边界」四条决策与被否决替代做法。
- **完成定义 DoD**：本阶段连续两次运行的产物逐字节相同（`tests/ugui/test_determinism.py` 通过）；Agent Note 校验器输出 `valid`。
- **验证**：`uv run pytest tests/ugui/test_determinism.py -q && python3 .agents/skills/mozi-agent-notes/scripts/validate_agent_notes.py`
