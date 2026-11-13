# 管线路线裁决交接包

状态截至 `fae6623`
下一段要做什么 等用户点名剩下的 audit 候选，选中后先落失败证据再改。已交付：audit#1（提交 `959e6e8`/`5a086a1`）、audit#15（提交 `199af4f`）与 `#comp` 语义规范（提交 `fae6623`）。

> 来源：2026-11-06 一轮架构体检/对标（mozi-overhaul 体检模式），**只读，未改任何代码**。
> 这轮结论的唯一持久载体是本文件：任务简报与候选清单不另存。
> 上一份交接 `.mozi/handoff/2026-11-06-uiir-fgui-fixes.md` 讲的是 uiir→fgui 的具体修复，
> 与本文件的层级不同（那是「哪条链有 bug」，这里是「该不该有这条链」）；引用它的条目时
> 一律读原文件，不要在两份之间做编号换算。

## 0. 目标与完成判据

**目标：** 现仓库在真实美术 PSD 上产不出可投产的 FairyGUI / UGUI 产物，且复杂度在持续增长。
本包不是要立刻改完，而是把「有没有成熟方案可参考」「我们的病在哪」「有哪些可落地的刀」固定下来，
让下游在批准后能直接开工。

**下一段工作的完成判据（判定通过/失败）：** 用户点名的每个 `audit#n` 都在真实语料上通过它
台账行里的「判据」，且 `uv run --project pyproject pytest -q` 不新增红。

**不在判据内：** 裁定整个项目「能不能投产」；部署、容量、值班。

## 1. 结论（等级已标）

1. `实测` 现存不存在「PSD → 可直接投产的 FGUI/UGUI 工程」的完整成熟方案。开源侧最接近的三个：
   `fairygui/psd2fgui`（MIT，工具停在 2022）、`simonoliver/UnityFigmaBridge`（MIT，吃 Figma 不吃 PSD）、
   `PSD2UGUI` 家族（PS 端 JSX 导出结构 + Unity 端模板 prefab 生成）。
2. `实测` 成熟方案的共同管线，正好是我们缺的四条：中间层只有一份文档树、控件形状由目标端模板决定、
   效果不烘焙（运行时 shader / TMP / FGUI filter）、只做一次性导入 + 下游定稿。
3. `实测` 我们的根因不是「修得不够」，是**定位越界**：工具在从像素推断 UI 语义（类型、状态、
   组件归属、复用），而 PSD 里没有这些语义。每补一条推断规则就多一条分支，真实文件立刻击穿。
4. `推断` 美术侧的税没有真正下降：所谓「零命名」仍要求几十个标记、合并调整层、只接受 Stroke、
   保留 `layer_id`、ASCII 文件名、理解「同 unique_id 复制智能对象」才算复用。实测真实文件标记数为 0。
5. `猜测` 坚持 PSD 路线能站住的定位只有两个：(a) 视觉 1:1 的初版生成器；(b) 编辑器内 AI/人做语义化。
   想要 (b) 而不降 (a) 的成本，当前路线走不到生产级。推翻方式：给出一个从不标注、也不推断、
   却能在真实语料上产出可直接接手 UI 的方案——现存方案里没有。

## 2. 切片台账

状态闭集：已验收 / 进行中 / 未开始 / 不做。「不做」的理由在表下。

| 编号 | 一句话内容 | 状态 | 判据 | 证据 |
| --- | --- | --- | --- | --- |
| audit#1 | 智能对象出图：`PICTURE_KINDS` 纳入 SO，且被当组件的 SO 组件体必须带自己的画 | 已验收 | `psd/new/按钮合集.psd` 跑 `uiir --assets` 后 `resources > 0`、`<displayList/>` 为空的文件数为 0 | 实测 `resources=328`、空 `<displayList/>` = 0；用例 `pyproject/tests/uiir/test_smartobject_pictures.py`；§3.2 的数字是修复前的 |
| audit#2 | 只留一条生成链：legacy 降级为素材切片器，组件树与出包只留 IR，删 `--engine` 三态 | 未开始 | `psd2ui build` 在 `psd/demo.psd` 与含 SO 的真实文件上产物结构一致；两套生成器中一套消失；`scripts/compare_fgui_engines.py` 删除 | 现状两套并存，见 §3.3 |
| audit#3 | 产物命名可读：组件/资产名 = 图层名（清洗后）+ 稳定短 id；非 ASCII 包名缺失映射时阻断而非警告 | 未开始 | 真实文件产物中每个组件名都能与其图层名对应；`NAME_NOT_IDENTIFIER` 升为错误级 | 现在是 `mo54jmt7.xml` / `r302c840f.png`，见 §3.4 |
| audit#4 | 效果真值：PS 合成图当视觉真值，psd-tools 只做结构解析；无 PS 时显式失败不静默降级 | 未开始 | 含 OuterGlow/DropShadow/调整层的屏，屏级像素 diff 进阈值门禁；`RENDER_FALLBACK` 让验收项失败 | 现在后端是空壳，见 §3.5 |
| audit#5 | 真实语料进门禁：`psd/new/` 的 5 个文件入库 + CI 基线（结构/图数/名数/像素 diff） | 未开始 | 语料被 `git ls-files` 跟踪，且基线在干净克隆上可复跑通过 | 现在整目录 untracked，见 §3.6 |
| audit#6 | 标记降级为可选提示：无标记也能出可用初版（图+文本+位置），标记只提升语义 | 未开始 | 无标记 PSD 产物的组件数与图片数与「按图层切」期望一致，不再退化成整画布一屏 + 每层一组件 | 见 §3.6 |
| audit#7 | 控件模板化：UGUI/FGUI 各一套模板（Button/List/Scroll/Toggle…），生成器只填槽位 | 未开始 | 新增一个控件类型不改生成器代码，只加模板与一行映射 | 现状映射写在 Python 里 |
| audit#8 | PS 面板二选一：做完（先实现 `fgui --check --json`）或删掉 | 未开始 | 面板「检查」按钮在真实 PSD 上返回非 0 并给出逐条 JSON；或文件消失 | 原型自述未验收，见 §3.7 |
| audit#9 | 验收外部化：`fgui-open` 从 pending 变成可复跑（XML schema 校验 + 屏级像素 diff + 人工打开清单） | 未开始 | `acceptance.json` 不再含无法复跑的项 | 见 §3.8 |
| audit#15 | 实例命名：reference 记录放置自己的 uid，实例取自己图层名；同 displayList 内撞名加计数后缀并记入 `report.json` 的 `instance_renames` | 已验收 | 两个放置的智能对象在产物里名字各不相同；撞名时得 `卡片`/`卡片2` 且上报一条 | 提交 `199af4f`；用例 `pyproject/tests/fgui_ir/test_generator.py` 的两条新用例；端到端实测见 §9 |
| audit#14 | 内联叶子同名：同一 displayList 内的 image/text 元素重名时同样加计数后缀并上报（本轮只修了组件实例） | 未开始 | 真实语料产物里每个 displayList 内的 name 唯一（按 `name=` 计数无重复） | 实测：`按钮合集` 的 `btn_common_ck_1#btn` 出现两次、`11奖励结算说明2` 的 `矩形 4305` 出现两次；`demo` 的 `ButtonTxt`/`ToggleBg.bg` 亦重复 |
| audit#10 | 继续提升 PSD 语义推断准确率 | 不做 | — | 见下 |
| audit#11 | 保留 `auto` 在两条引擎间自动切换 | 不做 | — | 见下 |
| audit#12 | PSD ↔ FGUI 双向同步 | 不做 | — | 见下 |
| audit#13 | 在 psd-tools 上追效果保真 | 不做 | — | 见下 |

- **audit#10 不做**：每提高一档准确率都要新增分支与特殊规则，真实文件仍会击穿；这是当前复杂度的
  生成器。要提升，改做 audit#6（降低对语义的依赖）而不是加推断。
- **audit#11 不做**：两条链都各坏一半时，「自动选一条」等于把失败模式随机化；先做 audit#2。
- **audit#12 不做**：对标到的所有方案都只做单向；双向要合并人工修改，成本远超收益，
  `fgui_read` 那 4130 行就是这条路的已付成本。
- **audit#13 不做**：psd-tools 是解析库不是渲染器，`pyproject/src/psd2ui/parse/effects.py` 的白名单只画 Stroke；
  追它等于替它写渲染器。效果真值走 audit#4。

## 3. 已完成项与证据（全部为只读调查，无代码改动）

命令均在仓库根、`078accb` 上跑过。

### 3.1 对标取证

- 4 类方案的身份、许可证、语料边界（开源/闭源/官方）见 §1 第 1 条。来源：GitHub 仓库页、
  npm 包页、FairyGUI 官方文档、Unity Asset Store / Unity China 商店页。
  `推断` 商业插件（Store 上的 PSDToUGUI、PSD to UI Importer）只读到描述与 README，
  未在真实语料上实测，成熟度可能高于公开信息，但改变不了「PSD 缺语义」这一前提。

### 3.2 真实 PSD 上 IR 链出 0 张图（audit#1 的失败证据）

```bash
uv run --project pyproject psd2ui uiir psd/new/按钮合集.psd --assets --out /tmp/uiir_real2
python3 -c "import json;d=json.load(open('/tmp/uiir_real2/uiir.json'));print(d['assets']['stats'],len(d['components']),len(d['references']))"
```

输出：`{'merged': 0, 'nodes_considered': 0, 'resources_exported': 0} 331 330`。
对照：同命令在 `psd/uiir_fgui_demo.psd` 上给 `{'merged': 3, 'nodes_considered': 38, 'resources_exported': 35} 5 61`。
该文件 332 层里 330 层是 `smartobject`；`pyproject/src/psd2ui/uiir/assets.py` 的
`PICTURE_KINDS = frozenset({"pixel", "shape"})` 把 SO 排除在外。
另有已知缺口：上一份交接 §9.2 记「智能对象定义侧为空，需把嵌入 SO 的 `smart_object.data`
落成临时 `.psb` 再解析，属新子系统，未动」——`<displayList/>` 全空的另一半原因在这里，`推断`。

### 3.3 两条链各坏一半（audit#2 的失败证据）

```bash
uv run --project pyproject psd2ui fgui --out /tmp/uiir_real2 --project /tmp/fguiproj --engine ir
find /tmp/fguiproj -name "*.xml" | wc -l; find /tmp/fguiproj -name "*.png" | wc -l
uv run --project pyproject psd2ui parse psd/new/按钮合集.psd --out /tmp/legacy
uv run --project pyproject psd2ui classify --out /tmp/legacy
uv run --project pyproject psd2ui assets --out /tmp/legacy
uv run --project pyproject psd2ui fgui --out /tmp/legacy --project /tmp/legacyproj --engine legacy
find /tmp/legacyproj -name "*.xml" | wc -l; find /tmp/legacyproj -name "*.png" | wc -l
```

- IR 链：332 个 XML、**0 张 PNG**，组件文件（`/tmp/fguiproj` 下随手一个）内容就是
  `<component size="84,84"><displayList/></component>`。
- legacy 链：3 个 XML、328 张 PNG，图名 `r302c840f.png`，`Screen.xml` 里整屏只有 1 个组件 `CommonButtons_lib`。
- 两套生成器并存的行数：`generate/fgui` 2331 + `generate/fgui_ir` 1385；仓库自带的
  `scripts/compare_fgui_engines.py` 文件头自己写着「Two generators exist at once」。

### 3.4 命名不可用（audit#3 的失败证据）

产物实证（都在 `/tmp` 下的临时产物里，不进仓库）：组件名形如 `mo54jmt7.xml`、图片名形如
`r302c840f.png`；IR 链的 `images` 目录为空。
包名直接取中文文件名，`uiir --check psd/new/按钮合集.psd` 只给一条
`NAME_NOT_IDENTIFIER` **警告**（不阻断）。

### 3.5 效果真值缺失（audit#4 的失败证据）

`psd/new/风系养成排行榜.psd`：`uiir --check` 报 3 条 `BAKED_ADJUSTMENT`（整棵子树烘焙）、
2 条 `EFFECT_NOT_PAINTED`（OuterGlow、DropShadow）。同文件层级统计：192 层里有
huesaturation 13 / brightnesscontrast 3 / curves 1 / colorbalance 1 / exposure 1 共 19 个调整层。
`pyproject/src/psd2ui/uiir/render.py` 的 Photoshop 分支注释自述「P0 尚未实现 Photoshop 导出，
已用 psd-tools 渲染」，并把 `RENDER_FALLBACK` 记成警告。

### 3.6 美术一个标记都没写（audit#5、audit#6 的失败证据）

```bash
uv run --project pyproject python /tmp/count_markers.py <psd 列表>   # 脚本内容：按 layer.name 匹配 (^|\s)[#@]
```

结果：`psd/demo.psd` 0/50、`psd/new/按钮合集.psd` 0/332、`psd/new/通用按钮库.psd` 0/8；
只有工具自造的 `psd/uiir_fgui_demo.psd` 是 27/71。
无标记时 `uiir --check` 报 `LAYOUT_NO_PACKAGE` 并退化：`按钮合集` 得到「1 个界面，1 个包，
331 个节点，330 个组件」。`psd/new/` 整个目录 `git status` 为 untracked。

### 3.7 PS 面板是未验收原型（audit#8 的失败证据）

`Tools/PSScripts/FGUIZeroNaming.jsx` 文件头自述「状态：原型。未在 Photoshop 上验收」，
且依赖的 CLI 契约写着「尚未实现，P0 落地」。

### 3.8 验收自证（audit#9 的失败证据）

`artifacts/demo/acceptance.json`：7 项 automated 全 `passed`，唯一手工项 `fgui-open` 仍 `pending`；
而「规范产物」的源 `psd/demo.psd` 标记数为 0。测试规模 23505 行，锁住的是同一套假设。

### 3.9 规模与范围（用于 audit#2 的取舍）

- 按目录：`uiir` 4679、`fgui_read`（FGUI→PSD 反向链）4130、`commands` 2617、`generate/fgui` 2331、
  `generate/html` 1803、`generate/fgui_ir` 1385、`classify` 1383、`verify` 1274、`parse` 1279、
  `generate/ugui` 1228、`assets` 1144。
- 历史：192 个提交，58 docs / 56 fix / 49 feat / 10 test；热点 `pyproject/src/psd2ui/commands/uiir.py`
  25 次、`pyproject/src/psd2ui/uiir/build.py` 15 次、`pyproject/src/psd2ui/generate/fgui_ir/generator.py` 15 次。

## 4. 进行中项

无。这轮只做调查，工作树相对 `078accb` 没有代码改动（`git status` 只有 `psd/new/` 等未跟踪语料）。

已排除的方案与理由（省接手人的时间）：

- **把 PSD 语义推断做得更准**（audit#10）：见台账下的理由。
- **改用 Figma/Sketch 作为输入源**（UnityFigmaBridge 的路线）：能一次性解决语义问题，但要换掉
  美术的上游工具链，超出代码改造范围，需产品决策；仅作参照记录，未进候选。
- **保留两条链并用 `auto` 择一**（audit#11）：两条都坏一半时无法靠自动选择收敛。
- **在 psd-tools 上追效果**（audit#13）：它是解析库，白名单只有 Stroke。

## 5. 下一步与第一个可验证切片

**等下一条指令。** 用户未点名时不要自行挑一项开工（这是「用户要方案」的强制停点）。

用户回复格式（任选其一即可开工）：`全部执行`、`执行 audit#1 audit#2 audit#5`、`只做低风险`、
`先按 A 路线细化 audit#1 audit#2 audit#5 再动手`、`不执行`。

**第一个可验证切片（批准 audit#1 之后照此开）：**

1. 先写失败用例：`pyproject/tests/uiir/` 下新增一条，断言「含智能对象图层的文档经 `--assets`
   后 `stats.resources_exported > 0`，且每个被当作组件的 SO 其组件体非空」。当前该用例必须红
   （红的样子就是 §3.2 的 `resources_exported: 0`）。
2. 最小改动：`pyproject/src/psd2ui/uiir/assets.py` 的 `PICTURE_KINDS` 与 SO 组件的绘制路径；
   规则同步进 `docs/psd-spec.md` §2.4，写明「SO 未被标记为组件时按图片出图」。
3. 同一命令复验：重跑 §3.2 的两条命令，`resources` 从 0 变为正数、空 `<displayList/>` 归零。
4. 派发独立验收：按 `docs/mozi` 的任务纪律第 5 条，动代码默认 `acceptance` 档，一个非作者
   实跑判据，并加一项反向检查（例如「只有一个 SO 的文档」「SO 内部有多层的文档」各一遍）。

不要在同一片里顺手做 audit#3（命名）：命名改动会改变产物路径，两个改动捆在一起就无法判断
是哪一个让像素/结构断言变绿。

## 6. 阻塞与开放问题

- **阻塞（唯一）：** 等用户裁决做哪几片。批准前不改代码、不提交。
- **开放问题 1：** 走 A 路线（定位为视觉 1:1 初版生成器，语义交给编辑器与人）还是 B 路线
  （继续结构化，但把标注压到 `btn_` 级别的一两个词）。A 与 B 对 audit#1、audit#2、audit#5 的
  做法影响不大，对 audit#6、audit#7 是互斥的。
- **开放问题 2：** `psd/new/` 的真实语料能否入库（含 327MB 的 `副本入口1.psd`，本轮因体积未测）。
  不能入库则 audit#5 需要另选载体（例如缩样 PSD + 基线图）。
- **开放问题 3：** 是否接受「无 Photoshop 即失败」这一硬约束（audit#4 的前提）。
  这会影响 CI 环境要求。

## 7. 缺口（接管方跑不了的验证 / 已降级的结论）

- `check_handoff.sh` 对本文件报 2 条 WARN：`psd/new/` 与 `psd/uiir_fgui_demo.psd` 取不到。
  这是**预期**：真实语料整目录 untracked，正是 audit#5 要解决的事；把它们当作「不存在」就
  会漏掉本文件的核心证据，所以保留并在台账里显式记账。

- `psd/new/副本入口1.psd` 327MB **未测**：`uiir --check` 的耗时与内存未知。§3.2 的结论只覆盖
  另外 4 个文件（280 / 332 / 14 / 192 层）。读者若需要全量数字，先单跑该文件并记录耗时。
- 商业插件**未实测**（§3.1）。关于它们「同样做不到生产级」的判断是 `推断`，不是 `实测`。
- 两条链在**同一批文件上产物的像素级差异**未测：本轮只对比了文件数与空/非空，没有做像素 diff。
  这正是 audit#4 与 audit#9 要建的装置；在它建成前，任何「哪条链视觉更准」的说法都是 `猜测`。
- FairyGUI Editor 内**人工打开**未复跑（本机版本 6.0.5，验收项 `fgui-open` 仍 `pending`）。
- 无独立验收角色可用时，上表所有判据都只能由作者自测；按 `docs/mozi/AGENTS.md` 的纪律
  记为缺口并标 `推断`，不以自测冒充独立通过。

## 8. 下一个会话先加载什么

1. `docs/mozi/AGENTS.md`（入口）→ `docs/mozi/local/USER.md`、`docs/mozi/local/MEMORY.md`、
   `docs/mozi/local/ARCHITECTURE.md`、`docs/mozi/local/LESSONS.md`。
2. 本文件 §0、§2、§5。
3. 走哪个 playbook：用户点名后，若动代码 → `mozi-mode` 的 bug-fix（audit#1、audit#3、audit#4、
   audit#9）或 feature（audit#6、audit#7、audit#8）；纯删减与收敛 → refactor（audit#2）；
   补语料与门禁 → feature（audit#5）。批准前的调查一律 investigate，不改代码。
4. GATES 档位：默认 `acceptance`（动代码派一个非作者）；audit#2 属高风险（一次删掉一条生成链），
   按 `full` 派两个（一个验收、一个冷眼审查）。
5. 替代检查（拿不到独立角色时）：按 §5 第 1、3 步的同一命令自测，输出贴进回复，结论标 `推断`。

## 复验基线（接手第一件事，逐条实跑）

```bash
# 1) 真实 PSD 上 IR 链出 0 张图（audit#1 的失败证据）
uv run --project pyproject psd2ui uiir psd/new/按钮合集.psd --assets --out /tmp/r1
python3 -c "import json;d=json.load(open('/tmp/r1/uiir.json'));print(d['assets']['stats'])"

# 2) 两条链各坏一半（audit#2 的失败证据）
uv run --project pyproject psd2ui fgui --out /tmp/r1 --project /tmp/r1proj --engine ir
find /tmp/r1proj -name '*.xml' | wc -l; find /tmp/r1proj -name '*.png' | wc -l
uv run --project pyproject psd2ui parse psd/new/按钮合集.psd --out /tmp/r2
uv run --project pyproject psd2ui classify --out /tmp/r2
uv run --project pyproject psd2ui assets --out /tmp/r2
uv run --project pyproject psd2ui fgui --out /tmp/r2 --project /tmp/r2proj --engine legacy
find /tmp/r2proj -name '*.xml' | wc -l; find /tmp/r2proj -name '*.png' | wc -l

# 3) 效果与标记
uv run --project pyproject psd2ui uiir --check psd/new/风系养成排行榜.psd
uv run --project pyproject psd2ui uiir --check psd/uiir_fgui_demo.psd

# 4) 规模（audit#2 的取舍依据）
git log --oneline | wc -l
git log --pretty=format: --name-only -200 | grep -v '^$' | sort | uniq -c | sort -rn | head -20
```

判据（与 §3 一致）：第 1 组 `resources_exported` 为 0；第 2 组 IR 链 XML 多 PNG 为 0、legacy 链
XML 少 PNG 多；第 3 组出现 `BAKED_ADJUSTMENT`、`EFFECT_NOT_PAINTED`、`LAYOUT_NO_PACKAGE`。

```text
结论：这轮把「无成熟方案可抄 / 根因是语义越界 / 13 片候选」固定成台账，代码零改动，等用户点名
证据等级：实测
证据：§3.2–§3.9 的 6 组命令与输出；.mozi/handoff/2026-11-06-pipeline-roadmap-decision.md
剩余不确定性：商业插件未实测（推断）；327MB 语料未测；两条链的像素级差异未测，故「哪条更准」仍是猜测
```

## 9. audit#15 的交付证据（2026-11-06）

- 复现（修前）：同一智能对象放两次 → `Screen.xml` 两个 `name="卡片副本"`，无法按名字区分。
- 根因：`pyproject/src/psd2ui/uiir/build.py` 的 reference 只记定义的 `smart.uid`，`generator.py` 的 `name_of` 只能按 uid 查名、查不到就取首个实例的图层名。
- 修法：reference 增 `instance`（放置自己的 uid）；`name_of` 优先用它；新增 `disambiguate_instance_names` 对同一 displayList 内的重名实例加计数后缀，逐条写进 stage 报告 `report.json` 的 `instance_renames`。
- 修后实测：`reuse.psd` → `卡片` / `卡片副本`（同 `src`）；`same-name.psd` → `卡片` / `卡片2` 且 `instance_renames` 有一条 `{from: 卡片, to: 卡片2}`。
- 独立验收：B 段 5 条判据全 PASS（`实测`）；其反向检查（`实测`+`推断`）指出旧 IR 兼容分支 `generator.py:275-283` 仍是「取首个实例名」的回退点，当前不可达，且即便走到也会被后缀兜住。
- 顺带发现：内联叶子（image/text）之间也会重名（`按钮合集` 的 `btn_common_ck_1#btn` ×2、`11奖励结算说明2` 的 `矩形 4305` ×2、`demo` 的 `ButtonTxt` ×2），本轮未修，记为 `audit#14`。
