# Agent Note: 以语义层承接零命名链路的第一阶段

Status: implemented

> 被取代：[用 PSD 自带的合并图当整屏真值](2026-10-27-fgui-zero-naming-screen-truth.md) — 部分：视觉真值来源改为「整屏免费用合并图、逐层才要渲染器」；本记录的身份、链接、包图与两条基线决策仍然有效。

## 问题

[零命名提案](../../proposed/architecture/2026-10-26-fgui-zero-naming.md)要求把 PSD 的语义来源从
「图层名 + 60 个 TAG」换成「`layer_id` + 智能对象 + 几何」，并分 P0–P5 落地。该提案的 P0 是
后续所有阶段的地基：没有稳定身份就无法增量，没有链接解析就无法复用，没有界面识别就无法
一界面一包。若把 P0 和生成器混在一起做，出错时无法判断是语义读错还是 XML 写错。

同时现有三端（HTML、UGUI、旧 FGUI）正在使用 `parse.reader`，它的节点 ID 按遍历序生成、隐藏
层被整棵丢弃、智能对象只被光栅化。直接改它会让三端产物同时漂移，因此需要一个与它并存的
语义层，而不是在旧树上加字段。

## 决策

### 新包 `src/psd2ui/uiir/`，只被新命令消费

`parse.reader` 的产物与 `01-parse` 合同不变；`uiir` 自己走一遍文档，回答旧树没问的三个问题：
身份（`identity`）、链接（`smartobjects`）、界面与包（`screens`）。唯一对 `parse` 的改动是把
`text.extract` 的图层级逻辑提成公共的 `extract_layer`，`01-parse` 的输出逐字节不变。

命令为 `psd2ui uiir`，写 `uiir.json`、`diagnostics.json`、`manifest.json`，`--check` 只报不写。
旧的 `fgui`、`html`、`ugui` 命令与产物不受影响。

### 身份分两级，且都不落在名字上

- 实例：`<docKey>:layer:<layer_id>`；整画布界面用 `<docKey>:canvas`。
- 组件：`so:<unique_id>`，故意不带文档键，因为「同 uuid 即同组件」正是智能对象的复用语义。

`layer_id < 0` 从不进入身份：整篇缺失时全文档统一走 `<docKey>:path:<父链哈希>:<序号>` 并报
`LAYER_ID_FALLBACK`；部分缺失报 `LAYER_ID_MISSING` 阻断。同文档内重复报
`LAYER_ID_DUPLICATE`，重复项在 uid 后追加序号以免两个节点共用一个身份。

FGUI item id 取 `sha256(package:uid)` 的前 8 位 base36（计划写的是 sha1，这里改用 sha256 以
满足仓库的弱哈希检查），宽度**固定为 8**；冲突时对 `package:uid#n` 再哈希并跳过已占用的 id，
不追加计数（会产出 9 位），也不把编号写成所有人的公共尾巴（会在碰撞组之间相撞）；
重试次数有上限，用尽即报 `ID_COLLISION` 阻断，而不是让两个身份共用一个 id。分配**按包整体做一次**，
不是逐节点做：逐节点时后一个同基础的 uid 会覆盖前一个，两个身份合成一个。

### docKey 由路径决定，改 PSD 文件名靠内容哈希迁移

`docKey` = 相对项目根的路径去掉扩展名。改名会换掉它下面的所有 uid，这是对「改名不破坏」的
唯一例外，所以 `manifest.json` 记录 `docs`（键 → 路径 + 哈希）与 `renames`：新键携带旧内容
哈希时按哈希认定改名，报 `DOC_RENAMED` 并留下可审计的迁移记录。

### 链接只加三件事，其余沿用 psd-tools

`SmartObject.kind/unique_id/open(external_dir=…)` 直接使用；本层只增加内容哈希、循环/深度守卫
（`LINK_CYCLE`/`LINK_DEPTH`，上限 3 层）和所有者判定：

1. 定义落在库根内 → 该库包（`Common`/`Shared`/`<模块>Shared`）；
2. `ui_project.json` 的 `owners.<uid>` 显式指定；
3. 其余取 `docKey` 字典序最小者。

同一 uid 的多个定义内容不一致时报 `SO_OWNER_CONFLICT`，并给出三条出路（改链接、
`owners`、用「通过拷贝新建」拆变体）。所有者相对上一份 manifest 变化时报
`SO_OWNER_MOVED`。

### 界面三步阶梯，包图由实际链接推导

有画板→每画板一屏；无画板但有 `#screen` 顶层组→每组一屏，剩余顶层内容报
`SCREEN_AMBIGUOUS`；两者都没有→整画布一屏，包名取 PSD 文件名。`#screen` 标记会从展示名里
剥掉。一个 `uid` 被同模块两个界面使用→自动落到 `<模块>Shared`；被两个模块使用且没有库文件
承载时报 `LINK_SCOPE`，不发明一个无人拥有的 `Shared` 包。链接文件直接放在库根（没有包目录）
同样报 `LINK_SCOPE`，因为「一个库目录一个包」对那种布局没有答案。

界面覆盖率在**每一条台阶**上都检查：画板或 `#screen` 之外还留有内容（只算真正被保留的
图层）就报 `SCREEN_AMBIGUOUS`。归属不到界面的节点不进入 IR，也不被塞进一个临时包名——
错误已经点名了它们。

依赖边只来自实际链接，不用声明；越界（界面互相引用、`Common` 反向依赖、跨模块用
`<模块>Shared`）与成环都报 `LINK_SCOPE`。

### 渲染拆两条基线，缺 Photoshop 必须可见

`psd-tools` 后端逐层导出 PNG，并把 psd-tools 不绘制的效果逐层报 `RENDER_FALLBACK` 且列出
样式名。基线 A 是同后端自比（阈值默认 0.1%，缺失/新增图层算结构变化），阻断；基线 B 是
Photoshop 基准与当前后端的逐层漂移排名，只出报告。

渲染与基线判定在**写盘之前**完成：否则渲染期新增的诊断（以及基线 A 的失败）不会进
`diagnostics.json` 与 manifest，产物看起来是干净的一轮。基线 A 失败同时置 `Built.blocked`
并写一条 `BASELINE_STALE` 警告——诊断码表里没有「基线失败」这个错误码，硬借一个会让码表
失去意义。manifest 记录的是**实际**产出像素的后端，不是请求的那个，否则回退后缓存键会说谎。

图片一律从 RGBA 数组重建后再编码：psd-tools 会把文档 ICC profile 挂到图层图上，直接保存
转换后的 Image 会让同一会话的第一次渲染与后续渲染产生不同字节。

## 数据契约

- `uiir.json`：`schema=psd2ui.uiir/1`，含 `project`、`screens`、`components`、`elements`、
  `references`、`states`、`assets`（P0 为空）、`documents`、`packages`。键排序、浮点四位、
  UTF-8 不转义，全部经 `ir.serialize`。
- `diagnostics.json`：`psd2ui.diagnostics/1`，码取自 §9.1/§9.2 的闭集，按
  （严重度、码、位置）排序去重。
- `manifest.json`：`psd2ui.uiir-manifest/1`，`docs`/`renames`/`owners`/`backend`/计数，外加
  `blocked` 与 `ok`：基线 A 是警告码，只写计数会让被阻断的一轮在产物里看起来是干净的。
- `render/render.json`：`psd2ui.render/1`；`reference` 是文件自带合并图的描述（没有则 `null`，
  见[整屏真值记录](2026-10-27-fgui-zero-naming-screen-truth.md)）；基线报告为
  `baseline-a.json`、`baseline-b.json`。
- P0 的 IR 只包含根文档的图层；链接文档只记录定义与审计，不生成它们的包（P3）。

## 验证

- `uv run pytest tests/uiir -q`：122 个测试，覆盖标记边界、身份稳定性（改名/插入兄弟）、
  无/部分/重复 `lyid`、SO 多实例同 uid、链接缺失/循环/超深、界面阶梯、包图越界与成环、
  两次构建逐字节相同、两条基线。
- 真实语料：`psd/demo.psd`（50 层，全部有 `lyid`，1 界面 1 包）、
  `Tools/psd2fgui-master/test/test.psd`（5 个嵌入 SO 实例，2 个 uid）。
- 本机没有 Photoshop，`render(backend="photoshop")` 会回退并报 `RENDER_FALLBACK`；基线 B 只能
  用人工产出的基准目录验证排序逻辑。
- 错误码覆盖：`LAYER_ID_MISSING`/`LAYER_ID_DUPLICATE`/`MARKER_CONFLICT`/`SCREEN_AMBIGUOUS`/
  `EFFECT_UNSUPPORTED`/`LINK_SCOPE`(库根裸文件) 有独立 fixture 并经真实 CLI 返回 1；
  `ID_COLLISION` 与渲染期文件名共用同一个分配器（`test_a_hash_that_never_separates_raises_instead_of_duplicating`）；
  `--check` 的参数冲突（与 `--out`、`--render`、基线参数）各有返回码 2 的用例；基线 A
  阻断路径有端到端用例（`test_a_failed_baseline_blocks_without_pretending_to_be_a_clean_run`），
  断言退出码、`BASELINE_STALE` 与 manifest 的 `blocked` 三处一致；
  `LINK_MISSING`/`LINK_CYCLE`/`LINK_DEPTH`/`SO_UNREADABLE`/`SO_OWNER_CONFLICT`/
  `SCREEN_NAME_CONFLICT` 由 build 级测试用注入的链接/双文档驱动，尚无「真链接 SO 的 PSD」语料
  ——psd-tools 写不出合法的链接智能对象，只有 PS 能产出。
- 跨模块 `LINK_SCOPE` 的判定按多模块写的，但一次构建只加载一张模块 PSD，所以它在本阶段
  不可达；真正生效要等多模块构建（P3）。

## 曾考虑的替代方案

- **直接扩展 `parse.reader`**：会让 HTML/UGUI/旧 FGUI 的 `01-parse` 产物同时漂移，违背
  「P0 不改现有三端产物」，因此改为并存的新遍历。
- **`layer_id` 缺失时用 `-1` 生成 uid**：所有缺失层会撞成同一个身份，再确定也没有意义；
  改为预检阻断或整篇兜底。
- **跨模块共享的嵌入 SO 自动放入 `Shared`**：会凭空造出一个没有库文件承载的包，掩盖「应该
  做成链接智能对象」这个真实问题；改为报 `LINK_SCOPE`。
- **把 psd-tools 与 Photoshop 的差异当成 CI 门禁**：两个后端已被实测证明不等价（投影/内外
  发光/斜面五类样式不绘制），门禁只会永远红或失去鉴别力；改为拆两条基线。

## 后果

- 新增 8 个源模块与 `uiir` 命令；`parse.text.extract_layer` 成为两处共用的公共入口。
- P0 不产出可在编辑器打开的 FGUI 工程，也不实现增量合并与 preserve（分别是 P1/P1.5）。
- 已知缺口，需要真实文件或 Photoshop 才能关闭：
  - 画板识别只在单元测试的伪文档上验过；psd-tools 能读 `Artboard`，但写不出合法的
    `ARTBOARD_DATA` 块，本机没有可用的画板 PSD。
  - 链接 SO 的真文件、PS 侧 `relPath` 在另存/移动后的行为未验；链接错误路径用伪对象与
    注入链接验证。
  - `layer_id` 在 PS 自己存盘后的稳定性只验了 psd-tools 往返（`demo.psd` 与 `test.psd`
    往返后 50/43 个 id 全部不变）。
  - Photoshop 基准图导出脚本未编写：无本机 PS，写了也无法验证，留给 P1 的 PS 机器。
    整屏真值不再依赖它——合并图随 PSD 到达，见[整屏真值记录](2026-10-27-fgui-zero-naming-screen-truth.md)。
- 调整层判据不能用 `layer.kind == "adjustment"`：psd-tools 按子类命名 kind
  （`invert`/`curves`/`levels`…），字面比较永不成立，调整层会被当作图片导出。判据改为
  `isinstance(layer, AdjustmentLayer)`，fixture 用「给已有图层打 `Tag.INVERT` 后重开」得到
  真实调整层（psd-tools 构造不出调整层记录，但能读出来）。
- 测试暴露并修掉三处真实缺陷：用 `any(生成器)` 做带副作用的遍历会漏算后续兄弟（导致整棵
  子树被跳过）；PIL 直接保存带 ICC profile 的图层图导致首次渲染字节不同；调整层判据
  写成字面 kind 比较，使 `EFFECT_UNSUPPORTED` 成为死代码（由独立验收发现）。
