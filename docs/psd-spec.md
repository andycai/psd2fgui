# PSD 输入规范

> 本文是 psd2ui 项目中 **PSD 图层命名与输入结构的唯一权威规范**。
> 用途：① harness 检查输入源 PSD 是否符合规范；② 旧项目 PSD 改造的参考；③ 图层命名规范的唯一权威。
> 本文件取代 [`PSD转FairyGUI工程规范_v1.md`](PSD转FairyGUI工程规范_v1.md) 中的命名规范部分；v1 的 TAG 体系不再受支持，其代码也已删除（见[第 5 节](#5-v1-后缀已移除)）。
> 语义出处：标记语言实现于 `pyproject/src/psd2ui/uiir/`（词表闭集 `markers.py` 的 `MARKER_CODES`），结构检查实现于 `uiir/document.py`、`uiir/screens.py`、`uiir/smartobjects.py`，智能对象的出图/组件判定实现于 `uiir/build.py`。代码与本文**必须一致**：不一致即缺陷，以评审后的本文为准修复代码或本文（见[第 8 节](#8-修订规则)）。

## 0. 适用范围与链路

一条管线，两个节点消费图层名，**作用完全不同**：

| 环节 | 命令 | 图层名消费点 | 命名地位 |
| --- | --- | --- | --- |
| `ir` 节点（FGUI 语义层） | `psd2ui uiir <psd> [--check]`，或 `build fgui` 的 IR 引擎 | 名字尾部的**标记**（`#btn`、`@down`、`@page:x`）实际决定屏幕划分、组件根、状态、隐藏层保留、九宫格、槽位覆盖 | **本文权威管辖** |
| `classify` + 三端节点 | `psd2ui build [target …] --src <psd>` | 默认 `auto` 模式**不消费**名字做分类，只用名字派生展示名/文件名；但会解析图层名尾部的 `@状态` 标记写进 component-tree 节点，fgui 端据 `@up/@down/@over/@selected/@disabled` 生成五页 controller（`0,up,1,down,2,over,3,selectedOver,4,disabled`）与每张状态美术的 gearDisplay | 命名无硬性要求（见[第 4 节](#4-命名与身份约定)） |
| `classify` 遗留模式 | 已删除 | 名字尾部的 v1 后缀（`.btn`、`.sv`…）决定组件类型 | **代码与词表全删，任何链都不读后缀**（[第 5 节](#5-v1-后缀已移除)） |

本文其余部分以 **`ir` 节点**为权威基准。harness 检查输入 PSD 时，以第 2、3 节为判据。

## 1. 核心原则：零命名

1. **名字是给人看的标签，不是身份。** 程序身份来自 Photoshop 的 `layer_id`（图层实例）与智能对象 `unique_id`（组件）。
2. **改名不破坏任何东西。** 改图层名不影响身份、组件引用与增量同步；改 PSD 文件名会换 `docKey`（构建按内容哈希迁移并报 `DOC_RENAMED` 警告，这是唯一例外）。
3. **图层名可以是中文、空格、任意字符。** 只有名字**尾部**的标记语法被解析（[第 3 节](#3-标记语言唯一权威词表)），其余一律是普通名字。
4. **语义优先级**：PS 原生语义（kind、文本、智能对象、可见性）＞ 几何/像素推断 ＞ 面板标记 ＞ 项目配置（`ui_project.json`）。标记只在推断不确定时出现；推断不出来时落在安全的一侧（容器/图片），不猜交互。
5. **标记由 Photoshop 面板写入，不是美术手写的 DSL。** 美术不输入标记、不需要背词表；未知标记不会误伤人类名字。harness/改造者按本文判定标记。

## 2. 输入 PSD 的硬性要求（harness 检查清单）

每条给出：要求、违规后果（`错误`=阻断、`警告`=不阻断但必须可见）、**检查方法**（用 psd-tools 可读字段机械判定）。

### 2.1 存盘与图层 ID

| # | 要求 | 违规 | 检查方法 |
| --- | --- | --- | --- |
| 2.1.1 | PSD 必须由 Photoshop 存盘，保证每个图层带 `layer_id` | 部分层 `layer_id < 0` → `LAYER_ID_MISSING`（错误）；全部缺失 → `LAYER_ID_FALLBACK`（警告，结构路径兜底） | 遍历 `psd.descendants()`，`layer.layer_id >= 0` |
| 2.1.2 | 同文档内 `layer_id` 不得重复 | `LAYER_ID_DUPLICATE`（错误） | 收集全部 `layer_id`，出现重复即违规 |
| 2.1.3 | 同一库包的文件之间 `layer_id` 不得重复 | `LAYER_ID_ACROSS_FILES`（错误） | 库文档的 uid 是 `<包名>:layer:<id>`（见 4），所以 id 属于包而不属于文件；跨文件收集 uids，同一 uid 出现在两个文件即违规，指出两个来源文件 |

### 2.2 包划分（路径决定）

包由**路径**决定，见 [2.7](#27-包化导出结构检查器)：`screens/<名>.psd` 是界面包 `<名>`（一份文档一屏）；`screens/<目录>/` 整个目录是一个界面包 `<目录>`，目录下每份 PSD 各是一屏，组件名取文件名，全部导出；`library/<包名>/…` 与 `library/<包名>.psd` 是库包 `<包名>`（顶层组/智能对象各是一个组件）；其余路径声明不了包。

一个文件只属于一个包，一个包可以由多个文件组成（`library/<包名>/` 与 `screens/<目录>/` 都是这个意思），所以文档里仍然没有「第二个包」这回事：包名不重复、包不嵌套、包外内容这四类问题都随标记一起消失。`#screen`/`#lib` 不再声明包，`screens/` 文档的整个画布就是一屏，画板只是一个普通组。

| # | 要求 | 违规 | 检查方法 |
| --- | --- | --- | --- |
| 2.2.1 | 文档路径落在 `screens/` 或 `library/` 约定目录下 | `PACKAGE_PATH`（错误） | `roles.role_of(path)` 非 None |
| 2.2.2 | 包名取路径，不取图层名 | 无违规（规则本身） | 同上；`roles.role_of(path).package` |
| 2.2.3 | 一个包可以由多个文件组成（同一 `library/<包名>/` 或 `screens/<目录>/` 下多个 PSD）：包内 id 必须在这些文件之间唯一。实现上库索引按 id 建键、引用按 id 查库，所以**整个项目内** id 唯一（比 FGUI 的包内命名空间更严） | 组件 id 撞 → `LIBRARY_ID_ACROSS_FILES`（错误）；图层 id 撞 → `LAYER_ID_ACROSS_FILES`（错误） | 组件 id 由 `scripts/check_psd_structure.py --library` 跨文件比对（`structure.report_ids_across_files`）；uid 由 IR 构建比对已读文档的 uids（`uiir/build.py` 的 `report_uid_conflicts`）；冲突报错点名两个来源文件，不自动加前缀（前缀会随文件搬到另一个包而漂移） |

工作层级（`RootUI`、`Modules`、模块组）可以照旧保留，导出不看它们：它们和别的内容一样，都属于这唯一的一个包。一个包里有两份界面文档时，同一包内的界面组件名不能重复（`SCREEN_NAME_CONFLICT`），否则两份产物会写进同一个文件。

### 2.3 隐藏层

| # | 要求 | 违规 | 检查方法 |
| --- | --- | --- | --- |
| 2.3.1 | 隐藏层默认被**丢弃**（不出现在产物里） | 无违规（行为） | — |
| 2.3.2 | 要保留隐藏层，名字尾部须带 `@状态` / `@page:名` / `#keep` 之一，或其后代带（旧文件里带 `#screen` / `#lib` 的层同样保留：这两个 token 仍按标记解析，见 3.2） | 无违规（行为） | `not layer.visible` 且无上述标记 → 该层不会进产物 |

注意：只有带状态标记、`@page` 或 `#keep` 的隐藏层（及其祖先组）会留在产物里，其余隐藏子树整棵丢弃并在 `diagnostics` 留痕。

### 2.4 智能对象与复用

| # | 要求 | 违规 | 检查方法 |
| --- | --- | --- | --- |
| 2.4.1 | 复用 = 同一 `unique_id` 的多个实例（普通复制智能对象）；变体 = 「通过拷贝新建」（不同 `unique_id`） | 无违规（语义约定） | 按 `unique_id` 分组实例 |
| 2.4.2 | 链接智能对象的目标可以放在任何可读位置；不再要求库根或一级子目录。相对路径相对**所在 PSD 的文件目录**解析，绝对路径按存盘值使用 | 目标缺失/不可读 → `LINK_MISSING`（错误） | 读链接 descriptor 的 `relPath` / `fullPath`，按所在 PSD 目录解析 |
| 2.4.3 | 链接嵌套不超过 **3 层** | `LINK_DEPTH`（错误） | 逐层展开链接深度 |
| 2.4.4 | 链接不得成环 | `LINK_CYCLE`（错误） | 链接图判环 |
| 2.4.5 | alias 链接不支持 | 报不可读 | 链接 kind 为 `alias` |
| 2.4.6 | 同一 `unique_id` 的多个定义内容必须一致 | `SO_OWNER_CONFLICT`（错误） | 同 uid 定义对比内容哈希 |
| 2.4.7 | 根 PSD 之外的文档分两种：**链接到的**文档只登记定义、不生成内容；由库索引拉进来的 **kit**（界面里副本的归属库）作为独立包一起生成——跨包引用需要它存在 | 无违规 | 链接：`scan_links`；kit：`uiir/build.py` 的 `pull_library_documents` |
| 2.4.8 | 智能对象默认按**图片节点**出图：无角色标记、同文档内 `unique_id` 只出现一次、且 `component_id` 不在库索引里时，按图片导出 | 无违规（行为） | 图层 `kind == "smartobject"` 且不满足 2.4.9 的任一复用条件 |
| 2.4.9 | 复用载体按**组件**出图：满足任一条件即组件——名字尾部有角色标记（`#btn`/`#toggle`/…）、同一 `unique_id` 被多次放置、`component_id` 已被库索引认领。组件体必须带一张自己的图（首个实例的栅格） | 组件体为空图是缺陷（产物里 `<displayList/>` 为空，什么都画不出） | 复用条件见 `uiir/build.py` 的 `smart_object_is_component`；回归用例 `pyproject/tests/uiir/test_smartobject_pictures.py` |
| 2.4.10 | 出图取 Photoshop 存入的**放置栅格**（`layer.numpy()` / `topil()`），不回读画布合成，不重画；智能对象结构记录（`uid`、定义、链接、内容哈希）与图片**并存**，不二选一 | 无违规（行为） | 图片来自图层自身栅格；`documents[].nodes[].smart_object` 与 `definitions` 仍在 IR 里 |
| 2.4.11 | **`#comp` 让一个组成为组件**（只对组有效）。库文档（`art/library/`）的顶层组本来就组件（2.2）；界面里的组默认是普通组—一结构与可见性的容器、不算组件—而写 `#comp` 的那个组**单独成为组件**，有自己的组件描述与文件，其余组不受影响。它与角色标记同层不算冲突（角色标记本已让它成为组件）；与 `#group` 同层则是冲突（`MARKER_CONFLICT`）；放在智能对象上时它什么也不做，报 `COMP_ORPHAN`——智能对象是不是组件由 2.4.9 的三个条件决定，所以智能对象上只剩一个命名标签 | `COMP_ORPHAN`（错误）：`#comp` 写在了非组图层上。跨屏复制同一个 `#comp` 组得到的是两个互不同步的组件（要跨屏复用，把它放进库，2.2） | 带 `#comp` 的组在 `uiir.json` 的 `elements` 里带 `component: true`，并因此得到组件描述（`generate/fgui_ir/mapping.py` 的 `is_component_root`）；回归用例 `tests/uiir/test_build.py` |
| 2.4.12 | **状态不要用复制表达。** 组件的多外观必须写成**同一组件内**的 `@up`/`@over`/`@down`/`@selected`/`@disabled` 隐藏层。普通复制智能对象得到的是同一定义的另一次放置（同 `unique_id`，属复用）；「通过拷贝新建」得到的是新定义的独立组件（不同 `unique_id`）。两者都不会成为 up/down 状态 | 无违规（语义约定）。用复制做出来的状态在产物里是一张静态图或两个互不同步的组件 | 状态只来自 `@状态` 命名的子层（`uiir.json` 的 `states`）；组件内无 `@状态` 子层而只有多份副本时，说明状态没被表达 |

| 2.4.13 | **跨 PSD 复用的识别键是 payload 哈希，其次是组件 id。** 从 kit 复制组件到界面 PSD 时，Photoshop 给副本分配**新的** `unique_id`（实测），所以 uuid 不能跨文档桥接；副本的 payload 与 kit 原件**逐字节相同**（实测 sha256 一致），因此库索引记录原件 uid 与 payload 哈希，构建时按哈希把副本归一到 kit 的定义；哈希对不上时再按组件 id（库文件名去扩展名）匹配，覆盖链接放置与 payload 读不出的情形 | 无违规（语义约定）。两个键都对不上 → `LIB_UNKNOWN_COMPONENT` 警告，副本按图片处理 | 索引 `index.json` 条目的 `uid` 与 `content_hash`；`psd2ui library --check`；`uiir/build.py` 的 `pull_library_documents` / `_entry_for` / `resolve_copies`，回归用例 `pyproject/tests/uiir/test_smartobject_pictures.py` |
| 2.4.14 | **组形态组件的跨文件识别分三层，身份永远来自内容。** 组副本拿到新的 `lyid`（uid 由它派生），改 uid 等于伪造文档身份，因此不改名、改为在**选 key 的地方**重定向：①内容一致——`group_fingerprint`（`sha256(按名排序的直接子层：去标记名 / 可见性 / 相对 bbox / 内容摘要)`）命中 → 实例，无覆盖；②只有文字不同——`group_shape`（同一层树，叶子只记「文字/图片」）唯一命中，且逐层比较的差异**全部**落在带 `#slot=` 的文字层上 → 实例 + 文字覆盖；③差异含美术（颜色/图片/尺寸）→ 结构命中但差异不可表达 → **本地组** + `LIB_COPY_DIVERGED`，绝不静默换成库里的像素 | 无违规（语义约定）。结构也对不上 → 本地组，不报错；结构撞车（同尺寸、仅颜色不同的两个库组件）由图层名当 tiebreak，仍不唯一 → `LIB_AMBIGUOUS` | `library.group_fingerprint` / `group_shape` / `text_differences`、`uiir/build.py` 的 `library_group_components` / `library_copies` / `_match_copy`；回归用例 `tests/uiir/test_library_group_copies.py` |

| 2.4.16 | **`#group` 让一个组以高级组的形式留在产物里**（只对组有效）。界面里的组默认是**普通组**——FairyGUI 的普通组只在编辑器内有效，发布后消失，所以产物里是平铺的元素；写 `#group` 的那个组写成**高级组**：成员仍是同一个 displayList 里的兄弟，各自带 `group="<组 id>"`，组本体 `<group id name xy size advanced="true"/>` 排在成员之后。这样位置与显隐有一个手柄，不必逐个元素设置。它与 `#comp`、与任何类型标记互斥——但 `#comp` 不在类型族里，所以那条互斥是单独判的（`MARKER_CONFLICT`）：前者说「这个组是独立组件」，后者说「这个组留在父组件里」。嵌套时内层组也带 `group="<外层组 id>"`，运行时按 `GObject.internalVisible` 逐层串起来（编辑器样本的 27 个组无一嵌套，这一形态来自运行时而非样本） | `GROUP_ORPHAN`（错误）：`#group` 写在了非组图层上 | 带 `#group` 的组在 `uiir.json` 的 `elements` 里带 `group: true`；产物语法见 `pyproject/src/psd2ui/generate/fgui/schema.py` 的 `_COMPONENT_GROUP` 证据（`UIProject/assets/Basics/Main.xml`）；回归用例 `tests/fgui_ir/test_generator.py`、`tests/uiir/test_build.py` |
| 2.4.15 | **组件的形态决定产物形态。** 组组件产出 controller / `gearDisplay` / `#slot` 子对象；智能对象组件只产出**一张放置栅格**（实测：带 3 个状态层的 SO，产物是 `<displayList>` 里一张 `<image>` 加空 `<Button/>`）。所以组件必须是组，SO 只承载像素 | 无违规（语义约定）。把组件做成 SO 不报错，但产物没有状态与槽位 | 生成器对两种形态的产出；`docs/PS中智能体对象应用.md` 六 |
注意：智能对象内部若有多图层，出的是它扁平后的放置栅格——结构只保留在 2.4.10 的结构记录里，不在产物里。带角色标记的智能对象在 FGUI 里写成带 `extention` 的控件元素，组件体仍是它自己的那张图。

跨文件的副本（2.4.13）带 `--library-index` 构建时，产物一侧写的是**跨包引用**：实例带 `src`（目标组件 id）、`pkg`（目标包 id）与 `fileName`（目标描述文件），kit 包在同一次运行里先写出、并标记为可导出（实测：编辑器工程里 1224 条跨包引用都带这三个属性）。所以 kit 的 PSD **在 `art/library/` 下的位置**是**产物契约的一部分**：包名由路径给出（2.2），搬动或改名等于改引用的 `pkg`。

**身份与标签分开。** 引用里的 `component` 字段是身份（指向库里的组件），`instance` 字段是标签（这一次放置在哪），图层名在识别之后就不再参与判断——名字只在结构撞车时当 tiebreak（2.4.14）。所以复制后随手改名不会让副本失去复用，也不会凭空造出复用。

**2026-11-17 实测（`art/library/index.json` 与三份界面文档）**：库里有 17 个组件，其中 10 个是组形态、7 个是智能对象；10 个组形态组件的 `shape_hash` 两两不同，**结构撞车 0 次**，所以 `LIB_AMBIGUOUS` 与"名字当 tiebreak"这条分支在现有语料上一次都没触发（它是为"同尺寸、仅颜色不同的两个库组件"准备的，那类稿子还没出现）。放置侧：`Main.psd` 有 2 处组实例（另 2 个是智能对象），`ugui-kit-demo.psd` 有 8 处，**全部命中第 ① 层 `identical`**；其中 `Main.psd` 的 2 处带显式 `#override=title`。第 ② 层（只差文字）与第 ③ 层（`LIB_COPY_DIVERGED`）目前只有单元测试覆盖，还没有真实稿子触发过——美术改字或改色时才会第一次走到。

**一个文件里的副本要在另一个文件里才谈得上复用。** 一份文档只有一个包，包名由路径给出（2.2），所以文档内部的组不可能成为「另一个包」里的组件：要跨文件复用，就把它放进 `art/library/<包名>/` 的库 PSD，再从界面 PSD 复制。构造索引是为了**另一个文件**里的 kit；`pkg` 指向的是库文件路径声明的那一个包。

实测（2026-11-06，复用与标记的对照）：同一份 PSD 里「纯组复制一次」得到两个独立组件、`references` 为 0；「智能对象复制一次」与「无标记智能对象复制一次」都得到 1 个定义 + 2 条 `references`。所以复用与否只取决于 `unique_id` 是否共享。组要跨屏复用仍靠库（2.2）或内容识别（2.4.14）；`#comp` 只决定「这个组是不是一个组件」，不把两个副本变成一个共享定义；`#group`（2.4.16）只决定「这个组要不要作为高级组留在产物里」，同样不产生共享定义。

### 2.5 调整层与图层效果

| # | 要求 | 违规 | 检查方法 |
| --- | --- | --- | --- |
| 2.5.1 | 不接受调整层：必须先合并或烘焙到像素层 | `EFFECT_UNSUPPORTED`（错误） | `isinstance(layer, AdjustmentLayer)`（psd-tools 把调整层 kind 命名为子类名 `invert`/`curves`…，不要按字面 `kind == "adjustment"` 判断） |
| 2.5.2 | psd-tools 渲染只画 `Stroke` 一种图层样式；**其余任何启用样式**（DropShadow / InnerShadow / OuterGlow / InnerGlow / BevelEmboss / ColorOverlay / PatternOverlay / Satin…）逐层记 `RENDER_FALLBACK`（警告） | 警告非违规 | `layer.effects` 中启用项 |
| 2.5.3 | 文本层须带 text engine data（取文本、字体、字号、颜色、字距、行距） | 无违规（缺数据即导出为空文本，不另设诊断码） | `layer.kind == "type"` 且可提取 |
| 2.5.4 | 图层 bbox 应为整数（软要求） | 无违规（psd-tools 返回的 bbox 本身即整数，不另设诊断码） | `layer.bbox` |

### 2.6 尺寸与项目配置

| # | 要求 | 违规 | 检查方法 |
| --- | --- | --- | --- |
| 2.6.1 | 设计分辨率默认 1920×1080，由 `ui_project.json` 的 `design` 声明 | 无违规（配置） | 读 `ui_project.json`；无文件用默认 |
| 2.6.2 | `ui_project.json` 必须是合法 JSON 对象，字段类型正确 | 文件存在但畸形 → 构建直接报错（不静默回退默认） | `json.loads` + 字段类型 |

### 2.7 包化导出（结构检查器）

本节是 `scripts/check_psd_structure.py` 的判定依据，也是导出器的包规则：**包由路径决定**，图层名不参与。

```text
art/
├── screens/
│   ├── Setting.psd           # 界面包 Setting：整个画布一个界面组件 Setting
│   └── Shop/ShopMain.psd     # 界面包 Shop：本文件是界面组件 ShopMain
│       Shop/ShopDetail.psd   #   同一包里的第二个界面组件 ShopDetail
└── library/
    ├── Common/Btn.psd        # 库包 Common：顶层组/智能对象各是一个组件
    └── Shared.psb            # 库包 Shared
```

**归属规则（闭集）**：

1. `screens/<名>.psd` → 界面包：包名 = 文件名去掉扩展名，包根生成同名界面组件，图片写 `<包>/images/`。
2. `screens/<目录>/<名>.psd` → 目录是一个界面包 `<目录>`，每份 PSD 是它的一屏：组件名 = 文件名，写在包根并**导出**（一屏一个文件，互不覆盖）。
3. `library/<包名>/<文件>.psd`、`library/<包名>.psd` → 组件库包：包名 = `<包名>`；顶层节点（组**或智能对象**）是组件，写 `<包>/components/`。
4. 其余路径 → 声明不了包：检查器报 `LAYOUT_NO_PACKAGE`（错误），语义层拒绝出包（`PACKAGE_PATH`）。

构建时给一个包里的任意一份文件，就读整个包：目录下的兄弟 PSD 一起读进来（`roles.package_paths`），所以命令行不必逐个点名。

最近的一层约定目录胜出（`library/kit/screens/Shop.psd` 是界面包 `Shop`）。文档内部不再有第二个包：组名、图层名、`#screen`/`#lib` 都不声明包，整份文档就是一个包。旧版 `RootUI > Modules > <模块> > <界面>` 固定目录、`__` 前缀、以及 `#screen`/`#lib` 标记都已取消。

| # | 要求 | 违规 | 检查方法 |
| --- | --- | --- | --- |
| 2.7.1 | 文档路径落在约定目录下 | `LAYOUT_NO_PACKAGE`（错误） | `roles.role_of(path)` 非 None |
| 2.7.2 | 库文档至少有一个顶层组或智能对象 | `LAYOUT_PACKAGE_EMPTY`（警告） | `any(node.kind in {"group","smartobject"})` |

**检查与导出的分工**：`structure.check_tree` 是检查器，`uiir/roles.py:role_of` 是唯一的路径规则；检查器、导出器、库索引都调它，所以三者对同一份文档给出同一个包。`--strict-structure` 让警告也阻断。

**谁来出包**：`psd2ui build` 的 fgui 阶段只走 IR——`scripts/check_psd_structure.py` 与 `psd2ui uiir` 共用 `roles.role_of` 这一份路径规则，`screens/` 出界面包（一包可有多屏）、`library/` 出库包，不落在约定目录下直接报 `PACKAGE_PATH`。

`spec.json` 的形状与命令行 `--json` 一致（`psd2ui.structure-check/1`）。它单独成文件，因为本节的码表与 7.2/7.3 的 uiir 码表是两套闭集，混在一起会让「布局不合规」和「构建会失败」失去区分。

```bash
psd2ui uiir art/screens/ugui-demo.psd --check                    # 报告，不阻断
psd2ui uiir art/screens/ugui-demo.psd --check --strict-structure # 警告/错误都阻断
psd2ui uiir art/screens/ugui-demo.psd --out artifacts/ugui-demo --assets
python scripts/check_psd_structure.py art/screens/ --strict  # 目录扫描
```

目录扫描会连**诊断语料**一起判：`art/screens/` 里的 `uiir_fgui_negative.psd` 是故意违规的负向语料，`--strict` 扫整个目录时按设计失败（退出码 1）。验证单份文档是否合规用上面前两行。

**迁移**（仅当文件采用旧布局）：把界面 PSD 移到 `art/screens/<名>.psd`、把组件库移到 `art/library/<包名>/<文件>.psd` 或 `art/library/<包名>.psd`；`RootUI`、`Modules` 这些工作层级可以原样保留，导出不看它们；名字里的 `#screen`/`#lib` 不再是标记，留着不影响产物。

## 3. 标记语言（唯一权威词表）

### 3.1 语法

```ebnf
名称     := 人类部分 [ 尾部标记 ]
尾部标记 := 1*( " " ( 标记 / 状态 / 页 ) )          ; 以单个空格分隔，从尾部逐个剥离
标记     := "#" code [ "=" value ]
code     := 1*( "a".."z" / "0".."9" )               ; 小写，且在 3.2 闭集内
value    := 1*( 字母 / 数字 / "," / "_" / "-" / "." )
状态     := "@" ( "up"|"down"|"over"|"selected"|"disabled" )
页       := "@page:" 1*( 字母 / 数字 / "_" )
扩展     := 名字 状态                                ; 状态可紧贴名字：bg@down
扩展     := 名字 页                                  ; 页名同样可紧贴：bg@page:pressed
扩展     := 名字 标记                                ; 标记同样可紧贴：按钮#btn
                                                  ; 例外：纯数字 code 不认贴写
```

解析语义（实测自 `markers.parse`）：

- 名字按**单个空格**分词，从**尾部**逐 token 剥离；遇到第一个不是标记/状态/页的 token 立即停止——其后（更靠前）的一切都是普通名字。
- **标记可以紧贴名字**：`按钮#btn`、`前往#btn`、`文字#slot=title`、`底#keep` 与加空格的写法完全等价（实测 `markers.parse` 给出同一 base 与 markers）。没有任何 code 是数字，所以没有例外要记；面板写回的就是贴写形态（`pyproject/scripts/check_marker_panel.mjs` 抽取面板的 `composeName` 做断言）。
- `#Btn`（大写 code）**不是**标记并报 `UNKNOWN_MARKER`；`#bnt`（拼错）同样报。判据是**编辑距离**：与某个 code 只差一次编辑（换位算一次）或只差大小写才报，`#done`、`tag#done` 这类离所有 code 都远的名字安静留着。面板写入时必须用小写。
- 纯数字（`#1`）与 3–8 位十六进制（`#FF00AA`）留在名字里且**不**报警（`等级#1`、`icon#FF00AA` 是普通名字）。
- 带值规则：`#pin` 必须带 `=l,t,r,b`（四个 0/1）；`#slot`、`#override` 必须带非空值。无值 code 带值（`#btn=x`）、或带值 code 无值/值不合法（`#pin=bad`）→ 该 token 不是标记，报 `UNKNOWN_MARKER` 并留在名字里。
- 状态排序固定：`up → over → down → selected → disabled`；页名保持出现顺序、去重。

### 3.2 词表（闭集）

**结构标记**

| 标记 | 值 | 语义 |
| --- | --- | --- |
| `#keep` | 无 | 隐藏层仍保留进产物 |
| `#comp` | 无 | 这个组是一个组件（只对组有效，见 2.4.11） |
| `#group` | 无 | 这个组以高级组的形式保留在产物里（只对组有效，见 2.4.16） |

`#screen` / `#lib` 仍在词表里，但**不再声明包**（2.2）：它们只把 token 从展示名里剥掉，并让隐藏层保留（2.3.2）。保留这两个 code 是为了不动旧文件的展示名与产物；新文件没有理由写它们。

`#comp` **只对组有效**：界面里的组默认是结构，写 `#comp` 的那个组单独成为组件（2.4.11）。它与角色标记同层**不算冲突**——角色标记本来就让组成为组件，`#comp` 只是把这件事写明白；写在智能对象或其他非组图层上报 `COMP_ORPHAN`，因为智能对象是不是组件由 2.4.9 决定。

`#group` 同样**只对组有效**：它让这个组以高级组的形式留在产物里，位置与显隐有一个手柄（2.4.16）。它与 `#comp`、与任何角色标记都互斥，因为它们回答的是同一个问题的不同答案；写在非组图层上报 `GROUP_ORPHAN`。

**类型标记（role，同一层最多一个，否则 `MARKER_CONFLICT`）**

| 标记 | 语义 |
| --- | --- |
| `#btn` | 按钮组件；收集本层与子层的状态 |
| `#toggle` | 开关/勾选组件；收集状态。`#btn` 与 `#toggle` 同层**允许**（开关=带勾选态的按钮，豁免冲突） |
| `#list` | 列表 |
| `#scroll` | 滚动视图 |
| `#input` | 输入框 |
| `#combo` | 下拉框 |
| `#slider` | 滑条 |
| `#loader` | 动态加载器 |
| `#movie` | 序列帧/动画；子层按顺序各成一帧，导出为 `.jta`（`<movieclip>` 资源 + `<jta>` 显示对象） |
| `#item` | 列表项模板。只能放在 `#list` 组的**直接子层**上，且同一个 `#list` 下恰好一个：它成为编辑器 `<list>` 的 `defaultItem` 组件（按钮），其余子层各成一条 `<item>`，把自己的图片挂到模板的 `#slot=icon` 上、文本挂到 `#slot=title` 上。没有 `#item` 时 `#list` 组仍按滚动组件导出；有两个时报告歧义并按滚动组件导出 |

**属性标记**

| 标记 | 值 | 语义 |
| --- | --- | --- |
| ~~`#grid`~~ | — | **已删除。** 九宫格边界由构建期的像素检测给出（`assets/nineslice.py`），标记不再参与：写了不生效的东西比没有更糟。检测按"拉伸方向是否均匀"判定，方角底板同样合法；被拒绝时报告里给原因码（`border_too_wide` / `edge_not_uniform` / `degenerate_band` / `no_constant_band` / `low_confidence`） |
| `#pin` | `=l,t,r,b`（四个 0/1） | 边缘停靠标志。已解析；**当前版本无消费者**，仅供面板写入 |
| `#slot` | `=名称` | 槽位声明。uiir 链记录进 IR（当前无生成端消费）；build 链消费 `=title`/`=icon`：classify 写进 component-tree 节点，fgui 端把按钮的 title 文本提升为实例 `title` 属性、把 icon 图片转为 `icon` loader 并提升为实例 `icon` 属性 |
| `#override` | `=槽位名` | 组件实例的槽位覆盖，写在实例的**子层**上：文本子层→覆盖文本值；像素子层→覆盖贴图。可覆盖的槽位名以编辑器在该实例类型上提供的属性为准（按钮只有 `title` / `icon`，其余名字不写入产物并进 `06-fgui/report.json` 的 `slot_notes`）。组副本与智能对象副本都算实例 |

**贴写与空格完全等价**：`面板 #btn` 与 `面板#btn`、`按钮#keep` 与 `按钮 #keep` 都是同一件事。名字里确实需要 `#` 的那种情况不会被打扰：`等级#1`、`颜色#907d62` 既不生效也不报（纯数字与 3–8 位十六进制豁免）。

**`#grid` 与 `#9` 都已删除**：九宫格不再需要标记，边界从像素算出。带着这两个 token 的旧图层按普通名字处理，**不报诊断**——它们已经没有效果，唯一能给的行动建议是"删掉一个不起作用的词"，那是噪音。改造指引见第 6 节。

**状态与页**

| 写法 | 语义 |
| --- | --- |
| `@up` `@over` `@down` `@selected` `@disabled`（可独立 token 或紧贴名字，如 `bg@down`） | 组件状态；隐藏状态层因它被保留 |
| `@page:名`（独立或紧贴，如 `bg@page:pressed`） | 控制器页声明；隐藏层因它被保留；当前仅记录进 states |

**每一态都是可选的，也没有隐含的完整集合。** 只画 `@up` 的按钮很常见：它在悬停、按下、禁用时外观不变，这是设计选择，不是缺件。控制器照样生成五页（编辑器固定那五页），没画出来的那几页由 `@up` 那张美术顶上（缺 `@selected` 而画了 `@down` 时由 `@down` 顶上）——实测 `only @up → gearDisplay 0,1,2,3,4`、`up + down → @up 管 0,2,4 / @down 管 1,3`。所以少画态的结果是“那几个态看起来一样”，不是“点上去一块空白”。因此检查器不报「缺状态层」——唯一能给的行动是「把另外四态也画出来」，那是需求，不是缺陷。`psd2ui library` 的索引仍然如实记录每个组件带了哪些态（`states` 字段），要查就查那里。

### 3.3 冲突与警告

| 诊断码 | 级别 | 触发 | 处置 |
| --- | --- | --- | --- |
| `MARKER_CONFLICT` | 错误 | 同层出现两个类型标记（`btn`+`toggle` 组合豁免） | 只保留一个 |
| `MARKER_DUPLICATE` | 警告 | 同一标记重复出现 | 按第一个处理，删多余的 |
| `UNKNOWN_MARKER` | 警告 | 尾部 token（含紧贴名字的 `#词`）与某个 code 只差一次编辑（换位算一次）或只差大小写，或命中 code 但值不合法（`#btn=red`、`#pin=1,0,1`）；不足 3 个字符的 token、纯数字与 3–8 位十六进制不报 | 修正拼写或改为普通名字；typo 词保留在展示名里可见 |

## 4. 命名与身份约定

1. **资源名**：`<类型前缀>_<英文名>`，如 `btn_confirm`、`img_background`、`txt_title`。前缀取自组件角色（`btn/toggle/slider/combo/input/scroll/list/loader/movie`），没有角色时取元素类型（`img/txt/group/comp/item`）。英文名由图层名转写：ASCII 原样保留（驼峰切词并小写），中文转拼音（`pypinyin`），数字夹在词间也切词——`Btn确认_2` → `btn_que_ren_2`。名字只影响展示名、文件名与 `name` 属性，不影响身份（第 1 节）。多音字取 `pypinyin` 的首选读音，候选读音与选定值逐条记进 `06-fgui/report.json` 的 `name_notes`（`NAME_AMBIGUOUS`）。
2. **重名去重**：同一包内两个图层名转写出同一个英文名时，后出现的追加 item id（`NAME_CONFLICT`，同样记进 `name_notes`），同输入必得同名——不以出现顺序为身份。库组件建议直接在 PSD 里写英文组名（写一次，之后不再碰），中文留在屏内图层上。
3. **标记剥离**：`#` 之后的标记解析后从展示名剥掉（名字只影响展示名，不影响身份）；屏名/包名不再取名字，只取路径（见 2.2）。
4. **组件实例名**：一个实例的名字取**该实例自己的图层名**（转写成 ASCII，但不加类型前缀——放置的名字是标签，不是资源），不取组件的定义名——同一定义的多个放置是多个控件，必须能被分别引用。同一 displayList 内两个实例同名时（复制图层是常态），后出现的追加计数后缀（`ka_pian2`、`ka_pian3`…），替换逐条记进 `06-fgui/report.json` 的 `instance_renames`，不静默改名。
5. **身份格式**（供 harness 核对产物，不是输入要求）：图层实例 `<docKey>:layer:<layer_id>`；整画布界面 `<docKey>:canvas`；组件 `so:<unique_id>`；`docKey` = 相对项目根的路径去扩展名，项目根由 `--project-root` 给出（默认 cwd）——同一项目里它是常量，改它等于给每层身份与每个 FGUI item id 改名。**库文档例外**：`library/**` 的文档参与 uid 计算时用**包名**代替 `docKey`（`<包名>:layer:<layer_id>`、`<包名>:canvas`），因为 kit 拆文件是 Photoshop 的性能手段，不该换 id；跨包搬文件则换 id，那是另一个组件。同包两文件撞同一个 `layer_id` → `LAYER_ID_ACROSS_FILES`。缺失图层 ID 的层（`layer_id < 0`）兜底身份为 `<docKey>:path:<父链哈希>:<序号>`（该身份对插入兄弟不稳定，2.1.1 的错误就是要拦住它）；全文档缺失时另报 `LAYER_ID_FALLBACK` 警告。
6. **命名不参与判定**：不用图层名判定组件类型，对命名没有任何硬性要求；清洗/去重实现点是 `generate/fgui_ir/naming.py`。名字只决定展示名、文件名与 `<Package>Ids.cs` 里的常量名。
7. **id 常量**：每个包另外写一份 `<Package>Ids.cs`（`fguiproject/assets/<包名>/`），把 `name → item id` 写成 `public const string`。名字可以改，id 不能——要让代码稳定引用一个控件，就引常量。

## 5. v1 后缀（已移除）

> **状态：不存在。** v1 的后缀词表（`.btn`、`.sv`…）连同它的分类器、`component_rules.json` 与 `--mode suffix` 一起删了。任何链都不再读后缀：`X.btn` 就是一个叫 `X.btn` 的普通名字，与 `X` 没有关系。

新 PSD 一律按第 3 节的标记表达语义。旧稿的改法见 [6.2](#62-v1-后缀--新规范映射) 的逐条映射表——那张表是给人看的迁移指引，不是机器的规则。

## 6. 旧 PSD 改造指引

目标：把 v1 TAG 体系的旧 PSD 改造成符合本文的 uiir 链输入。按序执行，每步附验证。

### 6.1 步骤

1. **用 Photoshop 重新存盘**（另存一次即可）。目的：补齐 `layer_id`。
   验证：`uv run --project pyproject psd2ui uiir <psd> --check` 无 `LAYER_ID_MISSING` / `LAYER_ID_FALLBACK` / `LAYER_ID_DUPLICATE`。
2. **剥离全部 v1 后缀**：`X.btn` → `X`。后缀在 uiir 链是普通名字，不剥也能跑，但会污染展示名与检索；剥离是规范要求。
   验证：图层名不再匹配 v1 后缀（可用正则 `\.(btn|tmpbtn|sv|sld|tg|ipt|dpd|label|tmptxt|tips|iptlb|img|mark|fill|fillcolor|filled|vbar|vbarbg|bg|sliced)$` 扫描）。
3. **按包归位**（仅当文件还没放在约定目录下）：界面 PSD 移到 `art/screens/<名>.psd`（一份文档一屏；要共用一个包就放进同一个 `art/screens/<目录>/`），组件库移到 `art/library/<包名>/<文件>.psd`；工作层级怎么套都行，导出不看它们。
   验证：`--check` 无 `PACKAGE_PATH`。
4. **复用改智能对象**：普通复制 SO（同 `unique_id`）= 多实例；「通过拷贝新建」= 变体；跨 PSD 共享改为链接 SO，目标文件放哪里不限，库包由目标 PSD 的路径声明。单个、不跨文件复用的智能对象**不用打标记**，按图片出图（[2.4.8](#24-智能对象与复用)）。
   验证：`--check` 无 `LINK_*` / `SO_OWNER_CONFLICT`。
5. **烘焙调整层**：把调整层与被调整层合并为像素层。
   验证：`--check` 无 `EFFECT_UNSUPPORTED`。
6. **清理隐藏层**：无用隐藏层删除；要保留的状态层/参考层补 `@状态`、`@page:名` 或 `#keep`。
   验证：`--check` 报告的节点数与预期一致（只计根 PSD 的图层与组节点，不含链接库文档；被保留的隐藏层计入）。
7. **九宫格**：无需任何标记。边界由构建期检测给出，报告中每个可拉伸资源都带 `border` 与 `confidence`；被拒绝的资源带原因码，据此判断是加大边距、改掉沿拉伸方向的渐变，还是当作普通图。
   验证：`--out` 构建后 `uiir.json` 中该图片元素带 `"nine_slice": true`（`--check` 不写产物）。
8. **整体验收**：`uv run --project pyproject psd2ui uiir <psd> --check` 退出码 0；剩余警告逐条确认可接受（`RENDER_FALLBACK` 只在带 `--render` 的完整构建里出现，无 Photoshop 的机器上属预期）。

### 6.2 v1 后缀 → 新规范映射

只有「推断不确定、需要显式标注」时才打标记（优先靠推断与结构）；多数后缀直接删除即可。

| v1 后缀 | 新规范 |
| --- | --- |
| `.btn` `.tmpbtn` | `#btn` |
| `.sv` | `#scroll` |
| `.sld` | `#slider` |
| `.tg`（含 `item` 语义的勾选行） | `#toggle` |
| `.ipt` | `#input` |
| `.dpd` | `#combo` |
| `.label` `.tmptxt` `.tips` `.iptlb` | 无标记：文本层天然就是 label |
| `.img` `.mark` `.fill` `.fillcolor` `.filled` `.vbar` `.vbarbg` `.bg` | 无标记：像素层天然就是 image；滚动条/填充语义由几何推断 |
| `.sliced` | 无（九宫格改为自动检测） |

## 7. 检查命令与诊断码表

### 7.1 检查命令

```bash
# 只报诊断、不写产物；有错误退出码 1，干净则 0
uv run --project pyproject psd2ui uiir art/screens/ugui-demo.psd --check

# 指定项目配置与项目根（默认 cwd）
uv run --project pyproject psd2ui uiir <psd> --check --project ui_project.json --project-root .

# 只检查图层层级结构（2.7），不写产物；有错误退出码 1，干净则 0
uv run --project pyproject python scripts/check_psd_structure.py art/screens/ugui-demo.psd

# 组件库：写索引并列各包组件数；目录里有 PSD 没有可导出的顶层组或智能对象、组件 id 重复、id 不能当文件名时退出码 1（码表见 7.4.1）
uv run --project pyproject psd2ui library art/library
uv run --project pyproject psd2ui library art/library --check

# 指定目录：递归检查其中全部 .psd/.psb；--strict 让警告也导致退出码 1
# （art/screens/ 内含故意违规的负向语料，整目录扫会失败；验证单份文档用 .psd 路径）
uv run --project pyproject python scripts/check_psd_structure.py art/screens/ --strict
```

诊断规则：**错误码阻断**构建；**警告码**不阻断但必须全部可见（不允许静默降级）。

结构检查器的契约：

- 参数：一个或多个 `<文件或目录>`，外加 `--json`、`--strict`、`--no-recursive`、`--list-codes`。
- 退出码：`0` 全部通过；`1` 有错误（或 `--strict` 下有警告）；`2` 用法错误或目录内没有 PSD。
- 目录扫描：默认递归；不跟随目录符号链接；跳过 `.git`、`.hg`、`.svn`、`.venv`、`venv`、`node_modules`、`__pycache__`；`--no-recursive` 只检查第一层。
- `--json` 的 schema 为 `psd2ui.structure-check/1`，含 `files[].{path,status,ok,issues[].{severity,code,message,where}}` 与 `summary.{files,passed,failed,errors,warnings}`。`status ∈ {pass,warn,fail}` 只看本文件的错误/警告；`ok` 表示当前选项下是否计为通过（`--strict` 时仅有警告也会 `ok=false`）；顶层 `strict` 回显该选项。

### 7.2 错误码（阻断）

`LINK_MISSING` / `LINK_CYCLE` / `LINK_DEPTH` / `SO_UNREADABLE` / `SO_OWNER_CONFLICT` / `LAYER_ID_MISSING` / `LAYER_ID_DUPLICATE` / `LAYER_ID_ACROSS_FILES` / `MARKER_CONFLICT` / `ID_COLLISION` / `EFFECT_UNSUPPORTED` / `SCREEN_NAME_CONFLICT` / `LINK_SCOPE` / `PACKAGE_PATH` / `ADJUSTMENT_OVER_STATES` / `LIST_ITEM_ORPHAN` / `COMP_ORPHAN` / `GROUP_ORPHAN`

### 7.3 警告码（不阻断）

`RENDER_FALLBACK` / `BASELINE_STALE` / `LAYER_ID_FALLBACK` / `UNKNOWN_MARKER` / `MARKER_DUPLICATE` / `SO_OWNER_MOVED` / `DOC_RENAMED` / `BAKED_ADJUSTMENT` / `EFFECT_NOT_PAINTED` / `NAME_NOT_IDENTIFIER` / `LIB_LOCAL_EDIT` / `LIB_UNKNOWN_COMPONENT` / `LIB_COPY_DIVERGED` / `LIB_AMBIGUOUS`

两表是闭集（`uiir/diagnostics.py` 的 `ERROR_CODES` / `WARNING_CODES`）；本文列出全部成员，harness 可按字面比对。**表里每个码都有产出者**：没有产出者的码已从闭集与本文删除（实测 grep 源码计数为 0），因为一条永远报不出的诊断会让读者以为检查覆盖了它。

触发条件注意：`RENDER_FALLBACK` 需 `--out` + `--render`（或基线参数），`BASELINE_STALE` 需 `--baseline-a`，`DOC_RENAMED` 与 `SO_OWNER_MOVED` 需输出目录已有上一轮 `manifest.json`——纯 `--check`（不写产物）下只会出现 `LAYER_ID_FALLBACK` / `MARKER_DUPLICATE` / `UNKNOWN_MARKER` 三个警告。

**文档命名（`NAME_NOT_IDENTIFIER`）**：一份文档有三个名字——文件名（美术起的）、清单里的 `doc_key`（项目相对路径）、产物名。
产物名同时是 FGUI 包名与代码生成时的类名，所以只有 ASCII 字母数字/_/- 才能直接用。实测本仓库 7 份 PSD 里 5 份不满足（`提示-购买灵力-8w(1)` 等）。
两条出路，工具**不做音译**（凭空的 ASCII 拼写谁也没选过）：

```json
{"names": {"psd/提示-购买灵力-8w(1)": "WindowBuySpiritConfirm"}}
```

放进 `ui_project.json` 即可，值必须是 ASCII 标识符（不合规在**读配置时**就拒绝，而不是在生成器里）。不改文件名也不配 `names` 时逐文档报本码，
消息里同时给出按内容派生的 ASCII 键（`doc-8ee725f1`），便于在产物目录里认出同一份文档。

**图层样式（`EFFECT_NOT_PAINTED`）**：psd-tools 能画 `Stroke`/`ColorOverlay`/`GradientOverlay`/`PatternOverlay`（实测：描边把不透明区从 7690 px 扩到 17497 px；渐变把 1 种颜色变成 479 种），
其余 `DropShadow`/`InnerShadow`/`InnerGlow`/`OuterGlow`/`BevelEmboss` 实测**完全不画**（图层自身与合成后的颜色数、不透明像素数都不变），所以产物里没有它们。
这类图层照常导出（是「它自己少了样式」，不是「缺失」），逐层报 `EFFECT_NOT_PAINTED` 并列出样式名；不阻断，也不近似——编一个投影会把设计没有的边画上去。

**矢量形状**：`shape` 层不存像素而是几何，`numpy()` 为 `None`；实测 38 个形状里 32 个曾因此导出成全透明图。现改为走 `composite(force=True)` 取真实像素（含描边等已绘制样式），
IR 侧把有图的形状当图片元素输出；没有图的（裁剪层，其外观属于基底）由整组烘焙或报告覆盖。

**调整层与裁剪蒙版**（`ADJUSTMENT_OVER_STATES` / `BAKED_ADJUSTMENT`）：调整层不拥有像素，裁剪层只在基底不透明处可见，两者都不能单独导出成图（实测：`psd/风系养成排行榜.psd` 单独光栅化时 75 个资源里 38 个全透明）。工具改为把**整组**光栅化一次：`group.composite(force=True)` 会应用调整层（实测关掉 13 个调整层后 54.7% 像素变化、最大 ΔRGB 81），且该结果与「只显示这个子树后整文档渲染再裁剪」逐像素相等（ΔRGB = 0）。代价是该区域在产物中是一张图，内部装饰不可再单独换图——因此报 `BAKED_ADJUSTMENT` 而不是静默处理。两种情形不自动烘焙：调整层**压在状态美术上**（展平会把状态合成一张图）报 `ADJUSTMENT_OVER_STATES`；调整层**没有任何组包围**（其效果覆盖整个文档）仍报 `EFFECT_UNSUPPORTED`，修法是把层移进它影响的图层组。

### 7.4 结构检查码（`scripts/check_psd_structure.py`）

| 码 | 级别 | 含义 |
| --- | --- | --- |
| `PSD_UNREADABLE` | 错误 | 文件无法由 psd-tools 打开或遍历 |
| `LAYOUT_NO_PACKAGE` | 错误 | 路径既不在 `screens/` 也不在 `library/` 下：没有路径就没有包名，无从导出 |
| `LAYOUT_PACKAGE_EMPTY` | 警告 | 库文档的顶层没有组或智能对象，导出后没有组件 |

一份文档是什么，只由路径决定（第 1 节），文档内部再怎么摆都改不了它，所以这一节只剩「它叫什么」和「它有没有东西」两件事可报。其余的形状检查（嵌套、重名、标记落点）都不再存在：文件之间不共享包名，文档里也没有第二个包。

#### 7.4.1 库模式（`--library`）

在库文档（`library/**/*.psd`、`*.psb`）里，组件是顶层节点：一个组，或一个智能对象。组件 id = 图层名剥离标记后的 base（会变成 `<id>.psd` 供界面链接）。

智能对象形态是常态而非例外：实测 2026-11-08，`art/library/通用按钮库.psd` 的 6 个组件全是智能对象，`art/library/Shared.psb` 的 `Button` 也是。组件的**状态与槽位**从它的内容里读——组读直接子层，智能对象读它内部文档（Photoshop 会把内容包在一个与对象同名的组里，这一层要看穿）。内部是图片（例如嵌入 PNG）的智能对象声明不了任何东西，不是缺陷；内部是文档但读不出来时，`psd2ui library` 在 `problems` 里点名该组件，状态与槽位按未声明处理。

`--library` 切换到这一套码表，两套互不覆盖。

| 码 | 级别 | 含义 |
| --- | --- | --- |
| `LIBRARY_ID_NOT_SEGMENT` | 错误 | 组件 id 不能直接当文件名（含 `/`、`\\`、`..` 或为空） |
| `LIBRARY_ID_DUPLICATE` | 错误 | 同一个库里组件 id 重复；id 是界面引用的键，必须唯一 |
| `LIBRARY_ID_ACROSS_FILES` | 错误 | 同一组件 id 在多个库文件里定义；报错点名两个来源文件，不自动加前缀（前缀会随文件搬到另一个包而漂移） |
| `LIBRARY_COMPONENT_EMPTY` | 错误 | 组件没有像素，导出后是空文件 |
| `LIBRARY_NO_COMPONENT` | 警告 | 库里没有可导出的组件（通常是散图层没有归组） |
| `LIBRARY_SLOT_EMPTY` | 警告 | 槽位标记没有值 |

**组件判定规则**（导出器与各读取方共用同一条，见 `psd2ui.library.document_root`）：
若顶层只有一个组、且该组的直接子层**全都是组**，它就是容器，容器透明、其子组才是组件；
否则顶层节点（组或智能对象）就是组件。这条规则由「恰好只有一个子组」单独判定是错的——
一个只含一个组件组加一个背景像素层的结果有恰好一个组，会把该组件当成根。

本表是检查器的闭集；脚本里的 `ERROR_CODES` / `WARNING_CODES` 是机械真源，`scripts/tests/test_check_psd_structure.py` 会把本表与脚本对拍。它与 7.2/7.3 的 uiir 码表互不覆盖。

### 7.5 规范报告（`scripts/check_psd_spec.py`）

一次回答「这份 PSD 是否符合第 2 节，要改哪里」。它不另判规则：§2.7 走 `psd2ui.structure`，§2.1–2.5 走 `psd2ui.uiir` 的诊断闭集（7.2/7.3）；本脚本只做三件报告该做的事——给每条发现补上小节号与调整动作、把诊断里的 uid 还原成人能找的图层路径、按「同一小节 + 同一动作」合并成待办清单。

两份码表在报告里都保留、互不合并：同一份文档可以既「布局不合规」又「能构建」，报告分别标注来源，各自的闭集不变（见 2.7 末「谁来出包」）。

两条规范要求没有诊断码（2.3.2 隐藏层、2.5.3 text engine data），由本脚本在两条链之外补判。它们的级别是**提示**：规范本身把「丢弃隐藏层」「缺数据即空文本」定为行为而不是违规，所以提示会进「需要调整的项目」，但**永不改变退出码**。

另两条提示同样只在本脚本判：它们要的是两条链的**合起来看**（谁被当成组件、哪些层带了角色标记），单一诊断闭集里没有这个视角。

| 码 | 级别 | 含义 |
| --- | --- | --- |
| `HIDDEN_LAYER_DROPPED` | 提示 | 隐藏层名字尾部没有 `@状态` / `@page:名` / `#keep`（历史 token `#screen` / `#lib` 也算），产物里没有它（2.3.2）；一个被丢弃的子树只报一次 |
| `TEXT_ENGINE_MISSING` | 提示 | 文本层没有 text engine data，产物里是空文本（2.5.3） |
| `DUPLICATE_COMPONENT_NAME` | 提示 | 同一个名字承载多份互不关联的智能对象定义（2.4.1）：改一处不同步另一处。同一 `unique_id` 的多次放置是复用，不报；两份都导出成图片时也不报（没东西要同步） |
| `ROLE_NAME_WITHOUT_MARKER` | 提示 | 名字暗示某个控件，而该层与其祖先都没有对应角色标记（3.2）：产物里没有该控件的语义。每个角色码报一条，只算代表整个控件的层（组 / 智能对象）；像素、形状与文本层是控件的零件，不报 |

两条名字启发式（`ROLE_NAME_WITHOUT_MARKER` 与 `DUPLICATE_COMPONENT_NAME`）直接与第 1 节「名字不是身份」相抵：它们只因为「名字说的和产物做的不一样」才存在，所以**只能是提示**，不得升为错误或警告。

名字里的角色**按标记与词表读**：标记（如 `#toggle`）优先，未打标记时看 `ROLE_NAME_HINTS` 词表（`scripts/check_psd_spec.py`）——`DropdownItem` 看起来像 `#toggle` 因为词表里 `toggle/checkbox/勾选/开关` 命中，不是因为名字里有 `dropdown`。词表声明的角色没有对应控件时（`Panel`、`Background`）不报：那些名字没声明任何控件。

词表只收能映射到 3.2 角色码的词（`btn`/`按钮` → `#btn`）；「页签」「图标」这类名字不声称任何角色，不造建议——这正是 3.1 对 `UNKNOWN_MARKER` 的同一个理由：误报一多，读者会忽略整个码。

- 参数：一个 `<psd>` 文件，外加 `--json`、`--strict`（警告也阻断）、`--project-root`。
- 退出码：`0` 无错误；`1` 有错误（或 `--strict` 下有警告）；`2` 用法错误。提示不计入判定。
- `--json` 的 schema 为 `psd2ui.spec-report/1`：`issues[]`（`code` / `severity` / `section` / `where` / `message`）、`notes[]`（同形，级别恒为 `note`）、`adjustments[]`（`section` / `fix` / `severity` / `count` / `codes` / `where`）与 `counts`。
- 不覆盖库模式：库 PSD 的规范在 7.4.1，用 `scripts/check_psd_structure.py --library`；本脚本对 `art/library/` 下的文档也只按界面文档规则判。

```bash
# 单份文档的规范报告：问题 + 需要调整的项目
uv run --project pyproject python scripts/check_psd_spec.py art/screens/ugui-demo.psd
uv run --project pyproject python scripts/check_psd_spec.py art/screens/ugui-demo.psd --json
```

## 8. 修订规则

1. **词表的单一机械真源**在代码：标记闭集 = `MARKER_CODES`。本文是规范的权威表述；代码是执行者。两者不一致 = 缺陷，须在同一变更中同时修复（不允许文档先行而代码滞后的漂移窗口）。
2. 修改词表、匹配语义、结构要求任一项，都必须同步更新本文，并跑一致性对拍（[第 9 节](#9-一致性对拍harness-自检)）。
3. 本文档只依据**实测**行为修订；引用代码写符号名（如 `markers.parse`），不写行号。

## 9. 一致性对拍（harness 自检）

验证本文词表与代码闭集一致（在仓库根执行）：

```bash
uv run --project pyproject python - <<'PY'
from psd2ui.uiir import markers
from psd2ui.uiir.diagnostics import ERROR_CODES, WARNING_CODES

print("markers:", sorted(markers.MARKER_CODES))
print("errors:", sorted(ERROR_CODES))
print("warnings:", sorted(WARNING_CODES))
PY

# 结构检查器的码表（7.4）
uv run --project pyproject python scripts/check_psd_structure.py --list-codes

# 规范报告的码表（7.5）
uv run --project pyproject pytest scripts/tests/test_check_psd_spec.py -q
```

把上面的输出与本文逐一对拍：

1. 第 3.2 节标记词表 ↔ `markers` 行；
2. 第 7.2/7.3 节诊断码 ↔ `errors` / `warnings` 行；
3. 第 7.4 节结构检查码 ↔ `--list-codes` 的两行；
4. 第 7.5 节规范报告码 ↔ 该测试（`test_local_codes_are_documented`）与 `test_rule_table_covers_both_upstream_closed_sets`。

任一集合不一致即本规范失效，先修一致再交付。
