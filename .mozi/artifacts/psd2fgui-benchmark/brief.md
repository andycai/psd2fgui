# 对标官方 psd2fgui — 改进候选清单

## 基线与参照

- 本工程：`psd2ui` @ `ae431c0`（2026-10-27 工作树）
- 参照：FairyGUI 官方 `psd2fgui` v0.9.0（`Tools/psd2fgui-master/`，zip checkout 无 .git，MIT 许可）。核心逻辑 `lib.js` 271 行 + `convert.js` 77 行；实测样例产物 `Tools/psd2fgui-master/test/test/`。
- 可比范围：PSD → FairyGUI 包的图层分类、按钮语义、文本保真、资源去重、命名清洗、id 体系、包结构。
- 不可比范围：官方不做自动分类、不做 verify/manifest/确定性，此类只作「超出官方」记录，不产生差距。

## 覆盖范围

- 已审：官方 `lib.js`/`convert.js`/`package.json` 全文与 `test/test/` 全部产物；我方 `generate/fgui/`（generator/schema/package/project/elements）、`classify/`（naming/suffix/auto/rules）、`uiir/markers.py`、`uiir/build.py`（states/pages/overrides 消费点）、`parse/fonts.py`、`assets/dedup.py`（scout 回报，父级已抽核关键论断）；我方实测产物 `fguiproject/assets/demo/`、`fguiproject/assets/minimal/`。
- 未覆盖：`uiir/fidelity.py`、html/ugui 端对 states 的消费深度（只确认 fgui 端零消费）；`classify/base.py` 全文；多态按钮对视觉真值的影响未实测（demo.psd 无状态层，无法跑出对照）。

## 改进候选

### #1 按钮多态：controller + gearDisplay 接缝断裂 `lens: quality` `类型: 能力缺失` `严重度: P1`
- 位置：`uiir/markers.py:66,77,152-177`（解析）→ `uiir/build.py:667-690,597-601`（收集进 IR `states/pages`）→ `generate/fgui/`（零消费）
- 问题/差距：官方把按钮子层的 `@up/@down/@over/@selectedOver` 生成为 `controller name="button" pages="0,up,1,down,2,over,3,selectedOver"` + 各状态图 `gearDisplay` 分页，缺 `selectedOver` 时复用 `over`/`down`（lib.js:189-197,207；实测 CheckButton.xml `pages="1,3"`、Button_Big.xml `pages="0,1,2,3"`）。我方 `@state` 已解析进 IR，但三个 generator 均不读 `states/pages`——`grep 'states|pages|controller|gearDisplay' pyproject/src/psd2ui/generate/` 仅命中 docstring（父级实测）。
- 证据：实测（上述 grep 与产物对照）；「IR 有、生成无」由两个 scout 独立回报且父级复核一致。
- 方案：fgui 生成器消费 IR `states/pages`：按钮组件内建四页 controller + 各状态 image 的 gearDisplay；补缺态复用规则（无 over→up，无 selectedOver→down 优先于 up，对齐官方 lib.js:191）；`CheckButton` 置 `checked=true`（lib.js:216）、补 `mode="Radio"`（elements.py 目前只映射 Check）。
- 收益：补上最大的半成品接缝；多态按钮是 FairyGUI 最常见控件用法；解析层已备，改动局部在 generate/fgui。
- 风险/回退：需新增 fixture PSD（现有 demo.psd 单态，测不到）；回退 = revert 单片。
- 验证：构造含 `bg@up`/`bg@down` 的 PSD，`uv run --project pyproject psd2ui build <psd> --out artifacts/x`，断言产物 XML 含 controller 四页与 gearDisplay 页号；全量 `pytest -q` 绿。
- 规模：generate/fgui 一片 + fixtures 一片。

### #2 文本保真：align/vAlign/alpha 不透传 `lens: both` `类型: 能力缺失` `严重度: P2`
- 位置：`parse/`（无 alignment 提取，grep `alignment` 在 parse/ 零命中，父级实测）；`generate/fgui/package.py:151-171`（只写 font/fontSize/color/text，无 align/vAlign/alpha）
- 问题/差距：官方输出 `align`（取 PSD typeTool.alignment()）、`vAlign="middle"`、图层 `opacity<255 → alpha`（lib.js:129-161）。我方 FairyGUI text 默认 vAlign=top，PSD 中垂直居中的文字（按钮 label 最常见）转换后会偏上；半透明文字层信息直接丢失。html 端是否有对齐/透明度补偿未核（未覆盖）。
- 证据：实测（代码位置与缺属性）；「视觉偏移」为推断，缺带对齐/半透明文本的对照 PSD 实拍。
- 方案：parse 提取 typeTool alignment 与 layer opacity → IR record 增字段（先判 `ir/serialize.py` 归属）→ fgui text 写 align/vAlign、任意显示对象写 alpha。
- 收益：文本是三端共同路径，parse 侧一处提取三端受益。
- 风险/回退：IR record 加字段触碰确定性契约（serialize.py 是唯一写点，需保持 manifest 字节稳定语义）；回退 = revert。
- 验证：多状态 fixture 里加一个 vAlign=center、opacity=50% 的文本层，构建后断言 XML 属性；html 端比对截图。
- 规模：parse + ir + fgui 三处，一片。

### #3 `@title`/`@icon` 实例属性提升 + loader `ui://` `lens: quality` `类型: 能力缺失` `严重度: P2`
- 位置：`uiir/build.py:693-707`（`#override=<slot>` 写进 IR `overrides`）→ 无 generator 消费（grep 实测零命中）；`generate/fgui/` 无 `ui://` loader
- 问题/差距：官方把子层文本提升为按钮实例 `@title`、图标提升为 `@icon`，标题自动居中且宽随根组件（lib.js:129-132,195-205）；icon 以 `loader url="ui://pkgId+resId"` 引用（lib.js:149-151）。我方按钮标题是普通 text 显示对象（实测 BlueBt_btn.xml:6），实例化处无法覆盖文案；`overrides` 机制 IR 侧已建、生成侧空转。
- 证据：实测（两个 scout 交叉 + 父级 grep）；`#slot`/`#override` 语义与官方 title 提升不同（前者是覆盖槽，后者是布局提升），为推断（基于 markers.py/build.py 语义阅读）。
- 方案：fgui 端消费 `overrides`：Button 扩展实例的 `title`/`icon` 属性提升自子槽；或按官方做 title 居中布局。二者取一，先定语义再动手。
- 收益：接通已有的 IR 机制，按钮可复用变文案——FairyGUI 按钮的标准用法。
- 风险/回退：`#override` 语义是否要顺带变更是接口设计题（INTERFACE-DESIGN 适用）；回退 = revert。
- 验证：fixture 按钮带 `@title` 槽文本，构建后断言 Button 实例元素带 title 属性且子 text 元素无 text 属性。
- 规模：generate/fgui 一片；含一次接口方案比较。

### #4 官方前缀命名协议兼容层 `lens: architecture` `类型: 能力缺失` `严重度: P3`
- 位置：`uiir/markers.py`（尾缀 `#code` 语法）vs 官方前缀 `Com*`/`Button*`/`@title`（lib.js:9-13,92-105）
- 问题/差距：两套语法不互通。拿到按官方约定命名的 PSD 无法直接用我方工具。
- 证据：实测（两方语法对照）。
- 方案（若执行）：在 markers 或 classify 前加一层「官方协议 → 我方标记」的翻译，仅作输入适配，不进 IR 后的阶段。
- 收益：接受存量官方约定 PSD。
- 风险/回退：双协议并存增加 classify 推理负担，且与 AutoClassifier 名盲原则（auto.py:36-39 强制名盲）张力大；回退 = 删适配层。
- 验证：官方 `test/test.psd` 转换后产出语义正确的按钮/组件。
- 规模：一片。

## 已达成或超出官方（不建议改动）

- **资源去重**：官方像素 MD5（lib.js:64-90，仅同尺寸同字节）；我方三级等价（`assets/dedup.py:8-10,59-114`：像素 sha256 / 九宫格指纹 / 可选 pHash）。超出，不建议。
- **命名清洗与防逃逸**：官方正则替换非法字符 + 冲突计数（lib.js:71-80）；我方字符白名单 + 文档级唯一 + 写边界防 `../`（package.py:28-42，naming.py:49-79）。超出，不建议。
- **id 体系**：官方随机 buildId（lib.js:22-33），每次转换 id 变化；我方 sha256 截断确定性 id（project.py:56-58），字节级可复现。我方更优，不建议。
- **包结构**：官方图片放 `/img/` 子目录（lib.js:84）；我方平铺 + 确定性排序 + `<publish>` 设置。纯整理差异，无收益，不建议。
- **分类能力**：官方仅 6 条命名规则；我方 16 个 `#code` 标记 + `@page` 多页 + `#pin` 锚定 + 点后缀家族 + 结构签名自动分类（名盲）。超出，不建议。
- **官方死代码**：`NO_PACK` 常量无消费、`createImage` 的 `scale9Grid` 形参无调用方传值（lib.js:16,221-228）——借鉴时不应照搬。

## 建议 / 可选 / 不建议汇总

- **建议执行**：#1（P1，接缝已半通，杠杆最大）
- **可选**：#2、#3（P2，文本保真与实例属性，均需先定小接口）
- **不建议**：#4（双协议维护成本与名盲架构冲突）；其余六项「已达成/超出」如上。
- 建议顺序：#1 → #2 → #3。

## 判据

- c1：含 `@up/@down/@over/@selected` 状态层的按钮，构建后 fgui 按钮组件 XML 含 `controller name="button" pages="0,up,1,down,2,over,3,selectedOver"`，各状态 image 带 gearDisplay 分页；缺态按官方规则复用（缺 over/down 回落 up，缺 selectedOver 且有 down 时回落 down）；Check 类按钮带 `checked`。Radio 不引入：分类器十类型无 radio，引入新类型超出本次批准范围，记为不适用（2026-10-27 判据修订）。
- c2：PSD 文本对齐与图层不透明度透传到 fgui text 元素：居中文本输出 `align`，垂直对齐输出 `vAlign`，不透明图层不再丢 `alpha` 信息。
- c3：按钮（button/toggle/checkbox）的 `#slot=title`/`#slot=icon` 子层被消费：title 文本子对象改名为 `title` 且不再携带 `text`，其内容提升为实例元素上的 `<Button title="…"/>`；icon 图片子对象转为名为 `icon` 的 `loader`，其 `ui://<包id><资源id>` 引用提升为同一实例元素的 `icon` 属性（官方 psd2fgui 的最终形态；2026-10-27 判据修订：措辞改为可判定的编辑器实证形态）。
- c4：`uv run --project pyproject pytest -q` 全绿。

## 批准记录

- 2026-10-27：用户回复「全部执行」→ 执行 #1 #2 #3；#4（不建议）与「已达成/超出」六项不执行。批准人：任务发起人（本会话）。


## 门禁 finding 处置（2026-10-27，B=GateB / C=GateC）

| 来源 | finding | 严重度 | 处置 |
| --- | --- | --- | --- |
| C | P2-1 `checked` 写在组件定义扩展，与钉死证据（仅实例上出现）不符 | P2 | 改：已提升到实例级（wire_button_slots 置 instance_checked，child_instance_element 写出；产物 Screen.xml/Dropdown_dpd.xml 实例带 checked、定义只留 mode） |
| C | P2-2 图片层 alpha 仍未透传（仅文本消费 opacity） | P2 | 仅记录：c2 判据范围为文本；图片 alpha 需树记录携带 opacity（schema 再升版），列后续候选 |
| C | P2-3 `@disabled` 记录后无四态页消费且无文档说明 | P2 | 改：psd-spec §0 build 行已注明「已记录、暂无消费，属已知缺口」 |
| C | P3-1 `wire_button_slots` 死参数 `displays` | P3 | 改：签名与调用点已删 |
| C | P3-2 重复 `#slot=title` 静默覆盖、未知槽位值静默跳过 | P3 | 仅记录：与官方同覆盖语义；后续可加 collect_warnings 告警 |
| C | P3-3 对齐只取第一段；justify 丢弃 | P3 | 仅记录：有测试钉死为故意行为；丢弃比写无效值安全 |
| C | P3-4 controller 无 selected 属性、title 子对象删 text 与样本微差 | P3 | 仅记录：两种形态编辑器等价，不影响确定性 |
| C | P3-5 classify 依赖 uiir.markers 的分层新边 | P3 | 仅记录：markers 是文档钦定共享语言；长期可将模块上移共享层 |
| C | P3-6 `test_slots_outside_a_button_are_left_alone` 名不符实 | P3 | 改：补真实非按钮组件（scrollview 带槽位）反向用例 |
| B | 边界：紧贴写法 `#slot`（无空格）静默不解析且无警告 | P3 | 仅记录：词表规定空格分隔（psd-spec §3.1），与 P3-2 同属「槽位语义踩坑面」，后续可加告警 |
| B | 观察：build 链不消费 `#btn` 等类型标记 | — | 无需处置：psd-spec §0 既定分层（类型判定归 auto/suffix 分类器；`@state`/`#slot` 是标注而非类型） |

## 执行结果（2026-10-27 收口）

| 判据 | 结果 | 证据等级 | 命令与输出 |
| --- | --- | --- | --- |
| c1 | PASS | 实测 | `uv run --project pyproject pytest pyproject/tests/classify/test_states.py pyproject/tests/fgui/test_button_states.py -q` → `11 passed`（先红 10 failed）；产物 grep：`Screen.xml`/`Dropdown_dpd.xml` 实例带 `<Button checked="true"/>` |
| c2 | PASS | 实测 | 同式命令（tests/parse/test_text.py + tests/fgui/test_text_fidelity.py）→ `15 passed`（先红 5 failed）；`BlueBt_btn.xml` 带 `align="center" vAlign="middle"`，`InputField_ipt.xml` 带 `alpha="0.30"/"0.80"` |
| c3 | PASS | 实测 | 同式命令（tests/classify/test_slots.py + tests/fgui/test_button_slots.py）→ `8 passed`（先红 6 failed）；B2 于独立管线落盘核对 `<Button title="Hello" icon="ui://…"/>` |
| c4 | PASS | 实测 | `uv run --project pyproject pytest -q`（仓库根）→ 主仓库 `1130 passed, 1 skipped, 0 failed`；B2 干净 worktree `1114 passed, 5 skipped, 0 failed` |

门禁：A 自测 + B 验收（GateB/GateB2，独立 worktree）+ C 审查（GateC/GateC2，两轮）+ D `gate.py check` **PASS**（full 级）。交付提交链：`64b1dc3…6a199bc`（base `c2b1d77`，候选 `6a199bc`，未推送）。剩余不确定性：FairyGUI 编辑器实开确认仍为人工项（closure `verified: false`）；图片层 alpha、`@disabled` 页、槽位告警见上表「仅记录」项。
