# Agent Note: 智能对象默认出图，复用才成组件

Status: implemented

## 问题

`psd/new/按钮合集.psd` 是 330 个智能对象铺在一张画布上，每个对象只有一层、名字没有复用意图
（名字尾部没有标记；`btn_common_11_0#btn` 里的 `#btn` 紧贴名字，当时按 §3 的语法不算标记——
**2026-11 起贴写也算标记**，本文描述的其余结论不受影响）。
`uiir` 把它跑成：0 张图、330 个组件引用、330 个组件描述，每个描述的 `<displayList/>` 都是空
的——界面里是 330 个指向空壳组件的实例，什么都看不见。

三个原因叠在一起：

- `uiir/build.py` 的智能对象分支把**每个**实例都写成「组件定义 + 引用」，定义用
  `components.setdefault` 造出来，没有 `children`、没有 `bbox`，也就没有任何内容；
- `uiir/assets.py` 的 `PICTURE_KINDS` 不含 `smartobject`，所以这些图层根本没进切图；
- 即使切了图也 join 不上：资源 usage 按图层 uid 记，而定义记录的 uid 是 `so:<unique_id>`。

## 决策

### 图片还是组件，由复用意图决定

`build.smart_object_is_component` 是这一处的唯一判定，三种情况才算组件：

1. 名字尾部有 `#comp` 或角色标记（`#btn`/`#toggle`/…）——美术点名要控件或可复用组件；
2. 同一 `unique_id` 在文档里被放置多次——一个定义多个实例，切片会把它悄悄变成 N 份拷贝；
3. `component_id` 已被库索引认领——定义归库，本层是它的实例。

其余一律按图片出图。`#grid`（九宫格，2026-11 前叫 `#9`）、`@状态` 这类标记不构成复用请求，仍是图片。没有这条判定
时，一个 SO 既当引用又当图片，产物里要么双画、要么都不画。

### 图片 = Photoshop 存入的放置栅格

`PICTURE_KINDS` 增加 `smartobject`，走 `pixels.layer_rgba`。实测（`按钮合集.psd` 前几层）：
智能对象的 `layer.numpy()` 与 `topil()` 逐字节相等、尺寸等于 `layer.bbox`。不回读画布合成，
也不重画——整屏真值与逐层真值都以文件存的为准（见
[用 PSD 自带的合并图当整屏真值](../architecture/2026-10-27-fgui-zero-naming-screen-truth.md)）。

### 组件体必须带自己的图，结构记录并存

被判定为组件的 SO，定义记录带首个实例的 `bbox`，并挂一个 `kind = "image"` 的子元素
（uid = 首个实例的图层 uid，`item_id_map` 把该 uid 也分配到定义所在包，资源才 join 得上）。
智能对象的结构（`documents[].nodes[].smart_object`、`definitions`、内容哈希、链接）照旧留在
IR 里：**出图和结构是两条记录，不二选一**。

`fgui_ir` 生成器随之修正：带 `bbox` 的组件按自身原点定位子元素。此前只有 `#lib` 包走这条
路径；SO 定义只能通过实例到达、不在屏幕根遍历里，于是把绝对坐标写进了组件体
（实测 256×83 的按钮体里图在 `xy="572,31"`）。

## 验证

```text
uv run --project pyproject psd2ui uiir "psd/new/按钮合集.psd" --out <dir> --assets
uv run --project pyproject psd2ui fgui --out <dir> --project <proj> --engine ir
```

- 修复前：`resources 0`、`elements 1`、`references 330`、330 个空 `<displayList/>`、0 张 PNG。
- 修复后：`resources 328`、`usages 330`（2 张像素相同合并）、`elements 331`、
  `references 0`、`components 1`（Screen）；`Screen.xml` 的 displayList 有 330 项，空
  `<displayList/>` 为 0，包内 328 张 PNG。
- 两次运行 `uiir.json` 的 sha256 相同（`0421e925…c33`），`psd2ui-assets/` 逐字节相同。
- 标记路径手工验证：把 `通用按钮库.psd` 的两个 SO 分别改名成 `… #btn` / `… #comp` 后，
  两个组件体各自带图（`<image xy="0,0">`），其余未标记的仍是图片。
- 回归用例：`pyproject/tests/uiir/test_smartobject_pictures.py`（真实语料，缺席时 skip 并说明）
  与 `pyproject/tests/fgui_ir/test_generator.py` 的
  `test_a_component_body_draws_its_picture_at_its_own_origin`（合成 IR，任何机器都跑）。

## 曾考虑的替代方案

- **每个 SO 都当组件，组件体来自展开内部 PSB。** 拒绝：IR 目前不描述链接/嵌入文档的内部
  （spec §2.4.7 的能力边界），展开会把多图层结构凭空造出来或整段丢掉。等内部展开实现后可以
  升级，那时「图片 + 结构记录」已经就位。
- **组件体用 `layer.composite(force=True)` 重画。** 拒绝：这是渲染器的输出，不是文件存的图；
  两者在放置栅格上实测相等，选择只影响「以后谁变了」——按真值规则取文件。

## 后果

- 未标记、未共享、也不在库索引里的 SO 不再产生组件记录，也就没有 `component_id` /
  `slots` / `unfilled_slots` 这些字段。带 `--library-index` 运行时它们仍按组件处理
  （`LIB_UNKNOWN_COMPONENT` 警告早就写着「本次按图片处理」，现在与行为一致）。
- 库索引路径上有一个**先前就存在**的缺口，本次未动：`build.ownership()` 收了
  `library_index` 却从未使用它，组件定义仍写在引用它的屏幕包里，而不是库包。对已知组件来说，
  库包与屏幕包会各有一份同名定义。这不是本次引入的，但新判定把「哪些 SO 走组件路径」
  缩到了库已知的那些，届时会更容易被看到。
- 组件定义只有一个尺寸：首个实例的 bbox。其他实例靠编辑器缩放；尺寸不同的实例变形由
  FGUI 负责，与本阶段无关。
- 组件体那张图的 item id 跟着**首个实例的图层 uid**走（资源 join 按图层 uid 记账）。因此把
  第一个实例删掉、留下另一个副本时，item id 会变，即使图没变。要改这一点得让 fit 图另用
  一个定义级 uid，目前没有第二个消费者要求它。
- 生成器里 `owners.get(child, (0, 0, 0, 0))` 的默认值本次未改成报 gap：`owner_boxes` 与
  `_place` 走同一组 `index.children` 边，因此内联子元素永不会缺失；缺失只意味着 IR 的父子
  链接自相矛盾，那是另一类缺陷。
- `component_owners` 的取法从「屏幕包用屏幕遍历 / 其他用自身 bbox」改成「有 bbox 就用自身
  bbox」。对既有 `#lib` 包**零行为变化**（`components[key]` 一直写 `bbox`，旧代码在
  `root_key is None` 时本就调 `owner_boxes`）：实测 `#lib` 那条既有用例在基点 `22519f8` 与
  候选上同时为绿。真正的行为变化只在屏幕包里带 bbox 的组件——本次新增的 SO 定义。
- `psd2ui uiir` 汇总行的「N 个组件」改为「N 个智能对象」：它数的是定义/所有者，不是产物里的
  组件描述，旧措辞在上述文件里与产物自相矛盾。
