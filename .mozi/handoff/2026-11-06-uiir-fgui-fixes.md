# uiir → FGUI 全量修复交接包

> 来源：2026-11-06 会话（PhotoCraft 造 PSD → uiir → fgui 全链路跑通）。
> 用户裁决：**全部修复**；第五节的码表与 §2.5.1 按「**改文档对齐实现**」。
> 语料：`psd/uiir_fgui_demo.psd`（正向，71 节点）、`psd/uiir_fgui_negative.psd`（诊断）。
> 造 PSD 脚本：`.tmp/ir-fgui-demo/{pc,build_psd,build_negative}.py`（`.tmp/` 不入库）。
> 状态截至 `cb12e19`（2026-11-06 15:22）。

## 九、接手复验（2026-11-07，第二个会话）

本文件初版把方案写成了完成时，实测树里没有这些改动。接手时逐条核过：

- **已落地**：§一 的 `_place` 守卫（由 `cec0b34` 顺带带进，不是本文件作者的提交）。
- **未落地**：§二 #1–#7、#9–#11，§三 #12–#15、#17–#18，§五 全部。判据：
  `package.py` 的 `ChildInstance` 无 `order`/`src` 字段；`states.py` 的 `STATE_PAGES`
  仍只 4 页；`schema.py` 无 `display_visible_attr`；`is_component_root` 不认
  `component` 标志；`mapping.UNMAPPED_ROLES` 仍列 list/loader/movie；`_overrides` 只扫子层；
  `commands/fgui.py` 无 `--library-index`；`write_settings` 无条件重写 `Adaptation.json`；
  `load_run` 仍以 `carries no asset slice` 拒绝纯文字文档。
- **已具备、无需动**：§三 #16 的「无拼音库、保持现状 + 报告 `renamed_components`」。
- 复跑基线（`/tmp/pickup`）：`Screen.xml` 里 8 个 component 实例排在全部叶子之前（`bg`
  第 10 位）、两张 `卡片源` 的 display `id` 都是 `lrcy5w6b`、`隐藏提示`/`页签` 无
  `visible="false"`、`#comp` 内容摊平进 Main、`list/loader/movie` 各报一条 gap、
  `Common` 5 张图 3 张无人引用。
- 结论：本文件此前描述的修复需要重新实现；不要把本文件当已完成状态读。

### 9.1 本次已落地（2026-11-07，逐项一个提交）

| 条目 | 提交 | 实测判据 |
| --- | --- | --- |
| #1 z 序 + #2 实例 id | `beda6f1` | `Screen.xml` 首项是 `bg`；两张卡 `js1mizyo`/`pxfkfhmb`，`src` 同为 `lrcy5w6b` |
| #3 `@disabled` 页 | `baf5e13` | 控制器 `…,3,selectedOver,4,disabled`；disabled 美术 `pages="4"` |
| #7 `#comp` | `f08f574` | `组件组` 成组件 `m88zo2gi`，两片叶子在它自己的 displayList 里 |
| #6 `#lib` 带 role | `2e9ae9a` | `Common/components/u6926qun.xml` 生成，gap 消失 |
| #4 隐藏层 | `e9e8222` | `隐藏提示`/`页签` 写 `visible="false"`；5 个状态板保留 gear 且不带该属性 |
| #5 role 载荷 + 根即叶子 | `9ef1658` | `via6dz8k.xml` 从 `<displayList/>` 变成一个 `<text input="true">` |
| #10 残留资源 | `afdb011` | Common 3/0、Main 25/0、Popup 2/0（listed/unused） |
| #11 纯文字文档 | `e913233` | 无 resources 的 run 可导出且 `resources: []`；命名了却不存在的图仍报错 |
| #12 `#list`/`#loader` | `32d30a0` | gap 4→2；`h91v9sbv.xml` 是 `overflow="scroll"` 且含行一/行二 |
| #18 共享工程分辨率 | `168445e` | 750x1334 后写 1920x1080 仍是 750x1334；报告出 `project_resolution_differs` |
| #14 库 id 带标记 | `fb4d2b3` | `components_of` 的 id 为 `card`（`card #comp` 去标记） |
| #17 auto + uiir 目录 | `179e4b0` | 先 `uiir` 再 `fgui`（无 01-parse）写出 Main/Common/Popup |
| §五 码表 | `7bd172a` | 闭集 15/13，与 §7.2/§7.3 逐字相等；`tests/uiir/test_diagnostic_codes.py` 钉住 |

### 9.2 仍未做（附理由，不要当完成为读）

- **#9 智能对象定义侧为空**：需要把嵌入 SO 的 `smart_object.data` 落成临时 `.psb` 再解析，
  属新的子系统。未动。
- **#13 `#override` 不可达**：两份语料里 `#override` 出现 0 次（实测 grep 层名），
  改动无法用真实文档验证；按「不可达的修复等于没修」留着，等有语料再改。
- **#15 非 button 的 title 槽**：录到的样例里非 button 实例没有放标题的位置（combo 的标题在
  item 列表，input 的占位在文本对象的 `prompt`）。只把文本值提走而没有落点会丢标题，故不动。
- **#12 `#movie`**：编辑器 movieclip 需要 `.jta` 资源，本管线不产出；现在保留为 gap 且理由准确。
- **#16 拼音库**：仍是「保持现状 + `renamed_components`」，等用户决定是否引入拼音依赖。

### 9.3 复验结果

- `pytest -q pyproject/tests/fgui pyproject/tests/fgui_ir`：183 passed。
- `pytest -q pyproject/tests/uiir`：只有 `test_naming.py::test_the_report_is_repeatable` 红，
  原因是 `psd/提示-购买灵力-8w(1).psd` 不在 `psd/` 而在 `psd/new/`，与本次无关。
- 全量 `pytest -q`：25 failed / 17 error，**与 `cb12e19` 上的失败集合逐项相同**
  （`acceptance`、`e2e`、`fgui_read` 依赖已被另一进程清理的 `artifacts/` 与 `fguiproject/`）。
- 期间另一进程提交了 `ec0d5a0 feat: add openfgui` 与 `ece2124 test(variants): ...`，
  与本文件的修复无关；`test_variants.py` 的那条 `return-in-generator` 就来自后者。

## 复跑基线

```bash
uv run --project pyproject psd2ui uiir psd/uiir_fgui_demo.psd --out artifacts/uiir_fgui_demo --assets
uv run --project pyproject psd2ui fgui --out artifacts/uiir_fgui_demo --project fguiproject --engine ir
uv run --project pyproject psd2ui uiir psd/uiir_fgui_negative.psd --check
uv run --project pyproject pytest -q pyproject/tests/fgui_ir pyproject/tests/fgui pyproject/tests/uiir
```

判据：两次 `fgui` 产物 shasum 相同；`Screen.xml` 的 displayList 与 PSD 文档序一致；同一组件两个实例的 display `id` 不同。

## 一、已修（唯一阻塞 bug）

`generate/fgui_ir/generator.py::_place` — 目标 role 未映射（`#list/#loader/#movie`）时仍写子实例，
`package.write_component` 抛 `component '…' is not described by package`，整次导出 exit 1。
已改为 `if not mapping.map_node(target_record).ok: continue`。

## 二、导出正确性（P0）

| # | 现象 | 落点 | 修法 |
| --- | --- | --- | --- |
| 1 | z 序被打散：`Screen.xml` 先写全部 component 实例、再写全部叶子，`bg` 排到第 10 位 | `generate/fgui/package.py::write_package`、`generate/fgui_ir/generator.py::_place` | `ChildInstance`/`InlineDisplay` 各加 `order: int = 0`；`_place` 传递增序号；`write_package` 合并两序列后按 `order` 稳定排序（legacy 全 0 → 行为不变） |
| 2 | 同一 SO 两个实例在 `Screen.xml` 里 display `id` 相同、名字都叫首实例 | `uiir/build.py`（reference 记录）、`generate/fgui_ir/generator.py::_Index`、`package.py::child_instance_element` | reference 增加 `node_uid`；`name_of` 优先用 `node_uid` 查名；`ChildInstance` 拆成 `id`（引用 key 的编辑器 id）+ `src`（目标组件 id） |
| 3 | `@disabled` 美术没有 gearDisplay，四态控制器只有 4 页 → 不透明底板永远盖在最上 | `generate/fgui/states.py` | `STATE_PAGES` 加 `disabled: 4`，`BUTTON_PAGES` 追加 `4,disabled`；同步 `tests/fgui`、`tests/fgui_ir` 的期望串 |
| 4 | 隐藏层（`#keep`、`@page:x`）导出成可见 | `generate/fgui/schema.py`、`package.py`、`generator.py` | schema 加 `display_visible_attr`；writer 在元素 `visible=False` 且无 gearDisplay 时写 `visible="false"`（有 gear 的状态层交给控制器，不写） |
| 5 | role 打在文字/图片层上时文字丢失（`#input` 出空 `<displayList/>`） | `uiir/build.py::_element_kind`、`generator.py` | `_element_kind` 的 role 分支保留 `text`/`shape` 载荷；生成器为「根节点自身是叶子」的情况补 root display（`component_element` 已支持 `display_elements[node_id]`），坐标取 0,0 |
| 6 | `#lib` 直接子组带 role → 组件整体消失（gap `kind 'btn' 没有对应的编辑器元素`） | `uiir/build.py`（库组件记录） | 库组件记录写 `kind:"component"` + `role:<code>`，与 `_element_kind` 同形；不要用 `_role_of` 的返回值当 kind |
| 7 | `#comp` 不生效，被当 wrapper 摊平进父屏 | `generate/fgui_ir/mapping.py::is_component_root` | 追加 `record.get("component") is True` |
| 8 | ~~`#9` 检测不出四边面板~~ | `assets/nineslice.py` | **不是缺陷**：四角为纯色的平板按 AC-5 必须拒绝（`CORNER_CONSTANT`）。修的是语料：`panel` 换成可切片的十字底板（已改为 `十字九宫格#9`）。只在文档里补一句说明 |
| 9 | 智能对象组件描述为空（`<displayList/>`） | `uiir/smartobjects.py`、`uiir/build.py` | 嵌入 SO（kind `data`）用 `smart_object.data` 落临时 `.psb` 后 `PSDImage.open` 解析，生成定义侧子节点；链接 SO 维持 §2.4.7 的能力边界（只登记） |
| 10 | 残留资源：`Common` 5 张图 4 张无人引用，`Main` 4 张 | `generate/fgui_ir/generator.py::_package_resources` | 改为从**实际写出的 displayList**（inline `src` + root display）收集资源 id，而不是从 IR 节点表推断 |
| 11 | 纯文字文档无法导出（`carries no asset slice`） | `generate/fgui_ir/generator.py::load_run` | 去掉「无 resources 即报错」，改为：只校验被引用到的资源文件确实存在 |

## 三、功能缺失（P1）

| # | 缺口 | 落点 | 修法 |
| --- | --- | --- | --- |
| 12 | `#list` / `#loader` / `#movie` 无编辑器元素 | `mapping.py`、`generate/fgui/elements.py` | 新增 `list`(overflow=scroll 的容器) / `loader`(image 或 loader 元素) / `movie`(movieclip) 的映射；不新增 schema 词汇，只用已取证的元素 |
| 13 | `#override` 不可达（SO 层没有子层） | `uiir/build.py::_overrides` | 除子层外，再扫**父组内与实例 bbox 重叠的兄弟层**上的 `#override=slot` |
| 14 | `unfilled_slots` 永远为空（fgui 阶段不传库索引；库 id 带标记） | `library.py::components_of`、`commands/fgui.py` | 库组件 id 改为 `markers.parse(name).base`；`psd2ui fgui`/`build` 增加可选 `--library-index` 并透传 |
| 15 | `#slot=title` 只对 button 生效 | `generate/fgui_ir/wire.py` | combo/scroll/input 的 title 槽同样提升（只提升文本值，不写 Button 扩展） |
| 16 | 中文显示名一律退化成 item id 文件名 | `generator.py::_file_segment` | 增加 ASCII 别名回退链：拼音? 不引入依赖 → 用 `English` 名字不可得时保持现状，但把「显示名 → 文件名」写进 report 的 `renamed_components`（已有），并在文档标注为已知限制。**待用户确认是否要拼音库** |
| 17 | `psd2ui fgui --engine auto` 与 `uiir` 流程不兼容（缺 `01-parse`） | `commands/fgui.py::_declares_packages` | 先在 `uiir.json` 里找 screens（IR 已写），缺失时才读 `01-parse`；两条链都能跑 auto |
| 18 | `ensure_project` 覆盖共享工程的 `settings/Adaptation.json` | `generate/fgui/project.py` | 已在库里的工程不重写 Adaptation（仅在不存在时写），其余 settings 保持固定内容 |

## 四、PhotoCraft 侧（上游，不在本仓库改）

- `layer.moveTo {position:"into"}` 先移动后报假失败（`target cannot be one of the moved layers or its descendant`）；组进组不动。
- `layer.new.group` 会吞掉当前选区并可能嵌套进活动组。
- `shape.create` 写出 `solidcolorfill`（SoCo 填充层），psd2ui 的 `PICTURE_KINDS` 不含它。

处置：本仓库只做「读 SoCo」的兼容（把 `solidcolorfill` 当作可栅格化的形状），上游三条记进报告，不改 PhotoCraft 源码。

## 五、文档对齐实现（不改代码）

- `docs/psd-spec.md` §2.5.1：调整层**不是**一律 `EFFECT_UNSUPPORTED`；实际行为是「所在组整体烘焙 + `BAKED_ADJUSTMENT` 警告」，只有孤立调整层（上面没有可烘焙的组）才报 `EFFECT_UNSUPPORTED`。
- `docs/psd-spec.md` §7.2/§7.3 码表：删掉**无产出者**的码（实测 grep 计数为 0）：
  `MISSING_STATE`、`TEXT_OVERFLOW`、`NINESLICE_CANDIDATE`、`INFER_LOW_CONFIDENCE`、
  `NO_RELATION_ON_FULLSCREEN`、`DEEP_NESTING`、`LARGE_COMPONENT`、`LARGE_IMAGE`、
  `UNUSED_ASSET`、`DUPLICATE_CROSS_PACKAGE`、`STALE_LINK`、`TEXT_EFFECT_BAKED`、
  `ASSET_MISSING`、`INVALID_XML`、`MANUAL_OVERWRITTEN`、`MANUAL_CONFLICT`、
  `NON_INTEGER_BBOX`、`FONT_FALLBACK`。
  同步删 `uiir/diagnostics.py` 闭集里对应项（闭集与文档必须一一对应）。
  例外：`UNUSED_ASSET` 若本次按 #10 落成产出者则保留。
- 补一句：紧贴写法 `面板#9` 既不生效也不报 `UNKNOWN_MARKER`（`_UNKNOWN` 锚定 token 开头），标记必须用空格分隔。
- 补一句：`#9` 的拒绝理由里 `CORNER_CONSTANT` 表示「四角纯色」，属预期而非缺陷。

## 六、已知环境事故

同一 worktree 有另一进程（`ofgui/` 任务）会清理未跟踪目录：`artifacts/<新目录>`、`fguiproject/assets/{Main,Common,Popup}` 被删过一次，`pyproject/tests/` 被改、`psd/` 多出 `uiir_fgui_demo copy.psd`。修复期间要错开，或另开 worktree。

## 七、每次收尾必跑

```bash
uv run --project pyproject pytest -q            # 全绿（当前基线已有 4 个与本次无关的 red：测试切 cwd 后仍找 psd/demo.psd）
python3 - <<'PY'                                # fgui 产物 z 序 / 重复 id 自查
import re, collections, pathlib
for p in pathlib.Path('fguiproject/assets').rglob('*.xml'):
    if p.name == 'package.xml': continue
    ids = re.findall(r'<[a-z]+ id="([^"]+)"', p.read_text())
    dup = [k for k, v in collections.Counter(ids).items() if v > 1]
    if dup: print(p, 'DUP', dup)
PY
```
