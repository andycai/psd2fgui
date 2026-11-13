# Agent Note: build 链消费 @state 与 #slot 标记，产物形态对齐官方 psd2fgui

Status: implemented

## 问题

对标官方 psd2fgui（`Tools/psd2fgui-master/`，v0.9.0）发现三个「解析/IR 已备、生成端断线」的
接缝：按钮 `@state` 状态层、文本对齐与图层不透明度、`#slot` 槽位。三者都以图层名尾部标记
表达（词表归 `uiir/markers.py`），而 build 链（parse → classify → fgui）此前完全不消费
标记——`02-classify/component-tree.json` 的节点既无 states 也无 slot，fgui 生成器只能把
状态层当普通常显图片、把半透明文本转全不透明、把按钮标题写成普通 text。

有两个会被未来维护者合理重新争论的取舍，记录在此。

## 决策

### 标记在 classify 解析，不在生成器解析

`classify/base.py` 的 `_tree_record` 用 `markers.parse(layer)` 把 `@state` 与 `#slot=title/icon`
写进树节点（component-tree schema `/2` → `/3`，可选键），生成器只消费树记录。备选是让
fgui 生成器直接解析 `layer` 名——被否：ARCHITECTURE 既定「生成器只消费分类产出的组件树、
不回读解析产物补信息」，且 classify 侧解析一次三端共享（html/ugui 后续可消费同一字段）。

代价是 build 链对 `psd2ui.uiir.markers` 的第一个依赖（classify → uiir 包）。markers 是
psd-spec §3 钦定的共享语言，不是 uiir 链私有语义，依赖方向可接受；若长期要保持两链
物理独立，应把 markers 上移到共享层，而不是复制词表。

### checked/title/icon 写在**实例**元素上，不写在组件定义上

官方 lib.js 把 CheckButton 的 `checked`、按钮的 `title`/`icon` 放进 `instProps`，写到父组件
displayList 里的**实例**元素；编辑器钉死样本（Demo_Button.xml、GridItem2.xml、TreeItem.xml）
也只在实例上出现这些属性。第一版实现把 `checked` 写在定义级 `<Button mode="Check"
checked="true"/>`——审查（GateC P2-1）指出这破坏「写出的形态必有编辑器实证」的证据纪律
（schema 声明 `extension_button_checked_attr` 的来源 note 明说 on component instances），
已改为实例级：`ComponentSpec.instance_checked/instance_title/instance_icon` 由
`wire_button_slots` 置位，`child_instance_element` 写出 `<Button …/>` 子元素。

终态与官方逐点对齐：title 文本子对象改名 `title` 且不携带 `text`；icon 图片子对象转为
`icon` loader（无 url）；值以实例属性承载（icon 为 `ui://<包id><资源id>`）。

### 状态→控制器页的回落规则照抄官方

`_gear_pages`：缺 over/down 回落 up 图；缺 selectedOver 且存在 down 图时回落 down（否则
up）。这与 lib.js:189-197 的 `imagePages[i===3 && images[1] ? 1 : 0]` 逐步等价，C 轮已对照
复核。`@disabled` 在词表接受、记录进树，但四态控制器没有它的页——已在 psd-spec §0 注明
为已知缺口（文档化而非静默）。

### 文本对齐的枚举映射以 psd-tools 为权威

EngineData 的 `ParagraphSheet.Properties.Justification` 是整数，映射为 **0=left、1=right、
2=center、3+ justify**（`psd_tools.constants.Justification`；psd.rb 的 TypeTool#alignment
同序）。注意 1 是 right 不是 center——想当然写反不会有任何测试失败，除非用真样本钉住
（demo.psd 的按钮标签即 center=2）。justify 无编辑器值，故意丢弃（写无效值更危险）。

## 验证

- 单元+集成：`pyproject/tests/classify/test_states.py`、`test_slots.py`、
  `pyproject/tests/fgui/test_button_states.py`、`test_button_slots.py`、
  `test_text_fidelity.py`、`pyproject/tests/parse/test_text.py`。
- 全量：`uv run --project pyproject pytest -q`（必须在仓库根执行；从 `pyproject/` 里跑会因
  `portable_path` 的 CWD 相对解析而误报）。
- 实跑：`uv run --project pyproject psd2ui build psd/demo.psd --out artifacts/demo`。

## 曾考虑的替代方案

**fgui 生成器直接解析 layer 名。** 被否：违反「生成器只消费分类产出的组件树、不回读解析
产物补信息」的分层契约，且 classify 侧解析一次三端可共享（html/ugui 后续可消费同一字段），
生成器侧解析则每端各写一遍。

**checked/title/icon 写在组件定义的扩展元素上。** 第一版实现走了这条路；审查指出钉死
证据（Demo_Button.xml、GridItem2.xml、TreeItem.xml）只在**实例**元素上出现这些属性，写
定义级等于让「写出的形态必有编辑器实证」的证据纪律出现缺口，且编辑器对定义级 checked
的行为无法离线确证。已改为实例级（GateC P2-1，修复轮 e6c51d6）。

**照官方样例给 controller 补 `selected="0"` 属性、给 title 子对象写 `text=""`。** 两种
形态在编辑器里等价；多写属性只会扩大 schema 声明面而无行为收益，故保持最小形态。

**Justification 枚举按「1=center」的直觉实现。** Photoshop 的实际枚举是 0=left、1=right、
2=center；写反不会挂任何测试，除非用真样本钉住（demo.psd 按钮标签即 center=2）。映射
以 `psd_tools.constants.Justification` 为权威并配枚举单测。

## 后果

代价：component-tree schema 升 `/3`（states/slot 为可选键，旧读方无版本校验、实际兼容）；
build 链新增对 `psd2ui.uiir.markers` 的依赖边；树记录新增字段使产物哈希链整体滚动一次。
收益：三个断线接缝闭合——多态按钮、文本对齐/透明度、按钮 title/icon 都从「静默丢失」
变成「有编辑器实证的产物形态」，且 classify 一次解析三端可复用。

已知缺口（brief 处置表「仅记录」项）：`@disabled` 无四态页；图片层 alpha 未透传（仅文本）；
重复 `#slot` 与未知槽位值静默跳过；多段混合对齐只取第一段。

## 覆盖缺口

- demo.psd 没有 `#slot` 层与 `@state` 层，集成产物对槽位/状态的覆盖只能靠合成树测试；
  带真实状态/槽位层的 PSD fixture 仍是缺口（B 轮验收以构造管线 XML 弥补）。
- `@disabled` 无页消费；图片层 alpha 未透传（仅文本）；重复 `#slot` 与未知槽位值静默
  跳过无告警。均已在 brief 处置表记录为后续候选。
