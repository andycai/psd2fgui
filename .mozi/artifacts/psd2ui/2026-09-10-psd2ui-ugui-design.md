---
artifact_type: design
feature_id: psd2ui-ugui
version: 3
status: approved
approved_at: 2026-09-11T16:43:39+08:00
frd: .mozi/work/artifacts/psd2ui/2026-09-10-psd2ui-ugui-frd.md
frd_version: 2
depends_on: [psd2ui-core, psd2ui-classify, psd2ui-assets]
allowed_paths:
  - src/psd2ui/generate/ugui/
  - src/psd2ui/templates/ugui/
  - src/psd2ui/commands/ugui.py
  - tests/ugui/
  - scripts/unity_import_check.sh
  - unityproject/
  - artifacts/demo/05-ugui/
verification:
  - uv run pytest tests/ugui -q
  - uv run psd2ui ugui --out artifacts/demo --project unityproject
  - bash scripts/unity_import_check.sh unityproject
---

# 设计：UGUI 链路

## 上游引用

- FRD：`.mozi/work/artifacts/psd2ui/2026-09-10-psd2ui-ugui-frd.md` v2
- 切片标识：`psd2ui-ugui`（`depends_on: [psd2ui-core, psd2ui-classify, psd2ui-assets]`）

本设计在 v2 基础上增加三件事：唯一根 prefab 与可打开场景（D-7）、组件粒度收敛（D-8）、显示名命名（D-9）。v1–v2 的决策（生成路径、依赖声明、TMP 两阶段引导、字体策略、映射与分辨率、产物布局）不变。

## 架构决策

### 1 生成路径：组件树 → IR 文件 → 批处理脚本 → Unity 自身序列化

不变。Python 侧只写 `build-plan.json`，C# 侧只做 API 调用并让 Unity 序列化。

### 2 工程骨架必须显式声明依赖

不变。

### 3 TMP 必需资源采用两阶段引导

不变。

### 4 字体策略

不变。

### 5 组件映射与参考分辨率

不变。

### 6 产物布局

不变：`Assets/PSD2UI/<name>/{Sprites,Fonts,Prefabs}`，本版新增 `Scenes`。

### D-7 唯一入口：一个承载完整层级的根 prefab，加一个引用它的场景

**问题（实测）**：工程里有 50 份按节点拆分的 prefab，`*.unity` 文件数为 **0**。组件树是 16 棵树的森林，于是**每个顶层节点各自成件、各自带一套画布缩放**（`Psd2UiBuilder.cs.j2` 对 `is_root` 节点加 `CanvasScaler`）。工程里没有任何产物代表完整界面。

**决策**：以组件树的唯一屏幕根（classify 契约 2、7）为入口，产出两件东西：

1. **根 prefab**：屏幕根的 prefab，含 `Canvas` + `CanvasScaler`（750×1334）+ `GraphicRaycaster`，以及**整棵界面层级**。
2. **场景**：`Assets/PSD2UI/<name>/Scenes/<屏幕显示名>.unity`，在默认场景（`NewSceneSetup.DefaultGameObjects`）中实例化该根 prefab。打开该场景即见完整界面，无需手工搭建。

把 Canvas 放进 prefab 而不是只放进场景：prefab 因此自包含，拖进任何场景都能直接显示；场景里只有一次实例化，不存在「场景与 prefab 各维护一份层级」的重复。

**不生成 EventSystem**：它不是任何验收条件要求的，且运行时交互模块可能引入对输入系统包的额外依赖。界面可见性不依赖它。此项在 FRD 的「不包含」范围内（业务逻辑、光照、相机高级配置），但需在此显式记录，避免被读成遗漏。

**被否决的替代做法**：

1. **把整棵层级直接摊在场景里，不出根 prefab**：场景与 prefab 会各有一份层级，两边都要维护，且在 Inspector 里无法作为一个整体复用。
2. **保留「每个顶层节点各一个 prefab，由使用者自己拼」**：这正是被否决的现状。
3. **只出根 prefab，不出场景**：使用者仍要手工把 prefab 拖进场景，不满足「打开即见完整界面」。

### D-8 组件粒度收敛到组件根，叶子内联

**问题（实测）**：50 份 prefab 里 38 份是纯图片/纯文本的叶子，拆得过碎。

**决策**：

- **组件根** = 类型不是 `image` / `label` 的节点（`button`、`toggle`、`checkbox`、`slider`、`input`、`dropdown`、`scrollview`、`container`）。屏幕根是 `container`，属组件根。
- 只有组件根生成独立 prefab。本样本：12 个组件根 + 1 个屏幕根 = **13 份** prefab（原 50 份）。
- 叶子（`image` / `label`）不生成 prefab，作为普通 `GameObject` **内联**在父级的层级里。叶子若有后代，其后代同样内联（本样本中叶子均为末端节点）。
- 组件根 prefab 内部，**后代组件根以嵌套 prefab 实例表达**，叶子内联。于是根 prefab 既是自包含的完整界面，又不会把子组件的层级复制一份——改子 prefab，界面随之更新。

**保存顺序**：按深度**从深到浅**处理组件根（同深度按节点 id），保证父级构建时子 prefab 资产已经存在；根 prefab 最后保存；场景在全部 prefab 之后保存。

**接线不跨 prefab 边界**：已实测核对当前样本——全部接线目标（`fillRect`、`handleRect`、`viewport`、`content`、`textComponent`、`placeholder`、`captionText`、`itemText`）**没有一个**是组件根，`fontAsset` 指向字体资产而非节点。因此接线始终在同一个 prefab 内部完成。若未来出现跨边界的接线，需要单独的设计（跨 prefab 引用），不在本版范围内，且必须在计划中作为显式前置检查钉住。

**被否决的替代做法**：

1. **全部内联、不生成子组件 prefab**：符合「叶子内联」但不满足 AC-3「判为组件根的节点都对应一个独立 prefab」。
2. **保留叶子 prefab，只是不再导出为顶层**：仍然是一堆碎片，违反 AC-12。
3. **用普通 GameObject 复制组件根，而不是嵌套 prefab 实例**：同一份层级出现多份拷贝，改一处不会同步。

### D-9 prefab 与界面对象以组件树显示名命名

- prefab 资产文件名 = 该节点的显示名（`<name>.prefab`）。
- prefab 内的 `GameObject` 名 = 显示名（叶子同样）。
- 显示名由 classify 保证文档级唯一且只含 `[A-Za-z0-9_-]`（classify 契约 8、D-6），因此 Unity 侧不需要再做消歧或转义。

**节点 id 仍保留**：`build-plan.json` 的 `id` 字段不变，接线、报告、验收断言继续按 id 定位；显示名只用于资产名与对象名。两者分清，「名字变了」与「结构变了」才可区分。

## 接口 / 数据 / 行为契约

### 契约 1：CLI

(`uv run psd2ui ugui --out <dir> --project <dir>`) 不变。

### 契约 2：中间描述文件（`05-ugui/build-plan.json`）

schema 递增为 `psd2ui.ugui-build-plan/2`。节点条目新增两个字段：

```json
{
  "id": "n000017",
  "name": "Slider",
  "type": "slider",
  "parent": "screen",
  "is_root": false,
  "component_root": true,
  "children": ["n000018", "n000019", "n000020"],
  "components": ["RectTransform", "Slider"],
  "...": "其余字段与 v1 相同"
}
```

- `name`：组件树显示名，非空、文档级唯一。
- `component_root`：该节点是否生成独立 prefab。
- `is_root`：是否屏幕根（`parent == ""`）。本版起至多一个节点为 `true`。
- 新增顶层字段 `"scene": {"directory": "Assets/PSD2UI/demo/Scenes", "file": "Screen.unity"}`，供 C# 侧直接使用。

### 契约 3：资源导入设置

不变。

### 契约 4：生成报告（`05-ugui/report.json`）

`prefabs` 只列组件根 prefab。新增 `screen` 块：

```json
"screen": {
  "prefab": "unityproject/Assets/PSD2UI/demo/Prefabs/Screen.prefab",
  "scene": "unityproject/Assets/PSD2UI/demo/Scenes/Screen.unity",
  "nodes": ["screen", "n000000", "…"]
}
```

- `nodes`：根 prefab 覆盖的全部节点 id，取自 `build-plan.json`（**派生自计划，不来自文件系统扫描**），因此重放可复现。
- 根 prefab 或场景缺失时，`warnings` 记录缺失并仍在 `screen` 中如实列出路径（不伪造存在）。

### 契约 5：批处理入口与日志

不变（`Psd2UiBuilder.Build` / `ImportCheck`，环境变量传入计划与结果路径）。C# 侧新增：嵌套 prefab 实例化、场景创建与保存、按显示名命名。

### 契约 6：确定性

不变。新增的命名与嵌套顺序都是确定性的（显示名来自组件树，处理顺序按深度与 id）。

### 契约 7：产物集合

| 产物 | 路径 |
|---|---|
| 组件根 prefab | `Assets/PSD2UI/<name>/Prefabs/<显示名>.prefab` |
| 场景 | `Assets/PSD2UI/<name>/Scenes/<屏幕显示名>.unity` |

- 上一次运行遗留、本次不再产出的 prefab（如历史上的叶子 prefab）必须删除；`Scenes` 目录同样清理。清理按「目录内容与计划期望集合取差集」进行，不扫全工程。

## 文件地图

| 文件 | 变更 | 职责 |
|---|---|---|
| `src/psd2ui/generate/ugui/build_plan.py` | 修改 | 读显示名与 `derived`；计算 `component_root`；确定屏幕根、prefab 集合与保存顺序；写出场景字段（契约 2） |
| `src/psd2ui/generate/ugui/generator.py` | 修改 | 报告写 `screen` 块、prefab 集合改为组件根；传递场景路径（契约 4） |
| `src/psd2ui/templates/ugui/Psd2UiBuilder.cs.j2` | 修改 | 嵌套 prefab 实例化、叶子内联、场景创建与保存、按显示名命名、清理差集（契约 5、7） |
| `src/psd2ui/generate/ugui/mapping.py` | 修改 | 新增 `COMPONENT_ROOT_TYPES`（除 image/label 外的全部类型）作为粒度判据的单一来源 |
| `tests/ugui/test_plan.py` | 修改 | `component_root`、屏幕根唯一、保存顺序、场景字段 |
| `tests/ugui/test_screen.py` | 新增 | 报告 `screen` 块、prefab 集合数量 = 组件根数、节点覆盖完整 |
| `tests/ugui/test_builder_template.py` | 修改 | C# 模板含嵌套实例化、场景保存与差集清理 |
| `tests/ugui/test_report.py` | 修改 | `prefabs` 与 `screen` 的新形状 |
| `unityproject/` | 重建 | 13 份 prefab + 1 个场景 |
| `artifacts/demo/05-ugui/` | 重建 | 计划与报告 |

## 执行边界

- `depends_on: [psd2ui-core, psd2ui-classify, psd2ui-assets]`（沿用既有依赖）
- `allowed_paths`：见 front matter。
- `verification`：见 front matter。

## 需求与验收映射

| 需求 | 验收 | 契约 | 路径 | 验证命令 |
|---|---|---|---|---|
| REQ-1、REQ-2 | AC-1、AC-2 | 1、5 | `project.py`、工程骨架 | `bash scripts/unity_import_check.sh unityproject` |
| REQ-3 组件根 prefab | AC-3、AC-8 | 2、7 | `build_plan.py`、C# 模板 | `pytest tests/ugui` |
| REQ-4 资源导入 | AC-5 | 3 | `project.py` | 同上 |
| REQ-5、REQ-6 文字与回退 | AC-6 | 4 | `fonts.py`、报告 | 同上 |
| REQ-7 参考分辨率 | AC-4 | 2、5 | 映射常量 | 同上 |
| REQ-8、REQ-9 入口与留痕 | AC-7、AC-9 | 4、5 | `generator.py` | `unity_import_check.sh` |
| REQ-10 确定性 | AC-10 | 6 | 全链路 | `scripts/check_determinism.py --full` |
| REQ-11 唯一根 prefab | AC-11 | 2、7 | C# 模板、`screen` | `pytest tests/ugui/test_screen.py` |
| REQ-12 可打开场景 | AC-11 | 5、7 | C# 模板、场景文件 | `unity_import_check.sh` + 产物存在性断言 |
| REQ-13 叶子内联 | AC-12 | 7 | C# 模板、`component_root` | `test_builder_template.py` |
| REQ-14 显示名命名 | AC-13 | 2、7 | `build_plan.py`、C# 模板 | `test_plan.py` |

## 回归风险

| 风险 | 观察方式 |
|---|---|
| 嵌套 prefab 实例化在批处理下失败或不稳定 | `unity_import_check.sh` 的编译/异常扫描 + 根 prefab 存在性断言；失败会显式报错而不是产出空层级 |
| 保存顺序错误导致父 prefab 引用了尚不存在的子 prefab | 计划内按深度排序；`test_plan.py` 断言顺序，`report.warnings` 会记录未写出的 prefab |
| 旧运行遗留的叶子 prefab 存活 | 契约 7 的差集清理 + `report.prefabs` 断言集合一致 |
| 接线跨组件根边界（未来文档） | 计划中对每个接线目标断言其为叶子或自身；越界即失败，而不是产出断掉的引用 |
| 场景引用旧 guid（prefab 改名后） | 每次运行重建场景；`screen.nodes` 覆盖断言 + 导入检查无异常 |
| 显示名重名导致资产覆盖 | 组件树保证文档级唯一；`test_plan.py` 断言 prefab 路径唯一 |
| 未生成 EventSystem 被误认为缺陷 | D-7 显式记录，FRD「不包含」覆盖 |
