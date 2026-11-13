---
artifact_type: plan
feature_id: psd2ui-acceptance
version: 8
status: derived
design: .mozi/work/artifacts/psd2ui/2026-09-10-psd2ui-acceptance-design.md
design_version: 8
---

# 计划：统一入口与端到端验收

## 任务单元序列

### T-01 聚合清单写界面入口

- **目标**：清单告诉使用者每端从哪儿打开（设计 D-9、契约 2 / FRD REQ-8 / AC-8）。
- **前置依赖**：无
- **范围**：`src/psd2ui/pipeline.py`
- **做法**：新增 `_html_entry(out_dir, html_dist)`、`_ugui_entry(out_dir, unity_project)`、`_fgui_entry(out_dir, fgui_project)`，值全部取自各阶段报告（html 取 `report["artifacts"]` 中的入口页路径；ugui 取 `report["screen"]["scene"]` 与 `["prefab"]`；fgui 取 `report["screen"]["component"]`），路径归一化复用既有 `target_label` / `_stripped` / `_relative_name`，使同一条目与 `outputs` 中逐字符相同。新增 `output_entries(...) -> dict[str, dict]`，在 `recompose_inventory` 里写入 `payload["entries"]`（键排序固定）。任一端报告缺入口字段时抛 `ValueError`，消息含端名与缺失字段，**不写空串、不伪造路径**。
- **完成定义 DoD**：`artifacts/demo/manifest.json` 含 `entries`，三个键俱全；`entries.html.path` 的字符串与 `outputs.html` 中同一路径逐字符相等；`entries.ugui` 含 `kind`、`path`、`prefab`；人为清空 ugui 报告的 `screen` 后 `recompose_inventory` 抛错。
- **验证**：`uv run pytest tests/e2e/test_manifest.py -q -k entries`

### T-02 三端拼装结构判定模块

- **目标**：把「打开即见完整界面」变成可自动判定的产物事实（设计 D-7、契约 6 / FRD REQ-9 / AC-9）。
- **前置依赖**：无
- **范围**：新增 `src/psd2ui/verify/assembly.py`
- **做法**：实现 `check_html(out_dir, html_dist)`：正则或解析取出入口页中全部 `data-node` 值，断言其序列等于组件树的深度优先序列，且屏幕根只出现一次。`check_ugui(out_dir, unity_project)`：读 `05-ugui/report.json` 的 `screen`；断言 `prefab` 与 `scene` 文件都在磁盘上；读 `<prefab>.meta` 提取 `guid`，断言场景文本含该 guid；断言 `screen.nodes` 集合等于组件树节点集合。`check_fgui(out_dir, fgui_project)`：读 `06-fgui/report.json` 的 `screen`；断言组件文件在磁盘上；用 `xml.etree` 解析该 XML，取出 `<displayList>` 直接子项的 `id` 序列，断言其等于组件树根的直接子节点序列。三者返回 `{"status": "passed"|"failed", "entry": <路径>, "detail": <失败原因>}`；`check_screen_assembly(...)` 汇总为 `{"html": {...}, "ugui": {...}, "fgui": {...}}`，任一端异常只影响该端的 `detail`。
- **完成定义 DoD**：对规范产物三端均 `passed`；人为改动 `Screen.xml` 的 `<displayList>` 顺序后 fgui 项 `failed` 且 `detail` 含两个序列的差异；删除场景文件后 ugui 项 `failed`。
- **验证**：`uv run pytest tests/acceptance/test_assembly.py -q`

### T-03 接受第八项与可见性项

- **目标**：验收报告从六项扩为八项，并判定交互可见性（设计 D-8、契约 3 / FRD REQ-10 / AC-10）。
- **前置依赖**：T-02
- **范围**：`src/psd2ui/verify/report.py`
- **做法**：`ITEMS` 按 FRD AC-3 顺序插入 `Item("screen-assembly", AUTOMATED)` 与 `Item("interaction-visibility", AUTOMATED)`；`REPORT_SCHEMA` 改为 `"psd2ui.acceptance/2"`。新增 `check_interaction_visibility(out_dir, html_dist, repo_root)`：先跑 `node tests/html/visibility_check.mjs <dist>`（`_run` 复用），再读 `04-html/report.json` 的 `derived`，断言组件树中每个 `slider` 节点都有对应的 `slider-fill` 条目，并断言该报告**不含** `fill_without_translucency` 告警。**本切片不重复度量填充尺寸**——`clip-path` 不改变布局盒，宽度类断言无效（见设计 D-8 v8）；进度可见性一律以脚本的逐列像素比对为准，本层只读其退出码。`evaluate` 签名增加 `fgui_project`，把 `screen-assembly`（结果写 `backends`）与 `interaction-visibility` 纳入自动判定。条目形状：无 `backends` 者与旧版相同；`screen-assembly` 必带 `backends` 数组并按「三端全通过才 passed」定状态。
- **完成定义 DoD**：`artifacts/demo/acceptance.json` 的 `items` 为 8 条、顺序与 FRD 一致、`screen-assembly` 带 3 个 `backends`；把某端结构改成不一致后该项 `failed` 且其它端仍为 `passed`。
- **验证**：`uv run pytest tests/acceptance/test_items.py tests/acceptance/test_visibility.py -q`

### T-04 变体路径与非适用记录同步

- **目标**：变体运行仍不据规范项判失败，且八条全部如实标 `not-evaluated`（设计契约 4 / FRD AC-4）。
- **前置依赖**：T-03
- **范围**：`src/psd2ui/verify/report.py`、`src/psd2ui/commands/build.py`
- **做法**：`not_applicable_reason` 文案中的「six canonical items」改为「eight canonical items」；`write_not_applicable` 的 `items` 自动跟随 `ITEMS` 变成 8 条、状态仍为 `not-evaluated`。`commands/build.py` 把 `fgui_project` 传给 `evaluate`；失败清单文案与项名保持不变（按 `id` 拼接）。
- **完成定义 DoD**：`uv run psd2ui build psd/demo.psd --out artifacts/demo --variant swap-fonts` 退出码 0 且写下 `acceptance-not-applicable.json`，其 `items` 为 8 条全部 `not-evaluated`；规范路径（无 `--variant`）下该文件不存在而 `acceptance.json` 存在。
- **验证**：`uv run pytest tests/e2e/test_variants.py tests/acceptance/test_report.py -q`

### T-05 更新使用文档

- **目标**：文档说明三端入口与读取方式（设计契约 5 / FRD REQ-5 / AC-5）。
- **前置依赖**：T-01、T-03
- **范围**：`README.md`
- **做法**：新增「界面入口」一节：HTML → `html/demo/index.html`；UGUI → `unityproject/Assets/PSD2UI/demo/Scenes/Screen.unity`（另附根 prefab `Prefabs/Screen.prefab`）；FairyGUI → `fguiproject/assets/demo/Screen.xml`（用编辑器打开）。说明 `manifest.json` 的 `entries` 是程序读取入口的权威字段，`outputs` 是完整产物清单。同步更新既有验收章节：六类验收项改为八类。
- **完成定义 DoD**：文档含三条入口路径与 `entries` 说明；文中出现的路径均真实存在于磁盘（可用一条 `grep` 提取后逐个 `test -f` 校验）。
- **验证**：`uv run pytest tests/acceptance/test_items.py -q -k docs`（若存在文档断言）或人工按文档打开三个入口

### T-06 端到端与确定性

- **目标**：新清单与八项报告在完整链路上成立且可复现（FRD REQ-6 / AC-6）。
- **前置依赖**：T-01、T-04
- **范围**：`tests/e2e/test_manifest.py`、`tests/e2e/test_determinism.py`、`artifacts/demo/`
- **做法**：`test_manifest.py` 断言 `entries` 三键与 `outputs` 的一致性、以及入口路径的形态（html 是 `.html`、ugui 是 `.unity` + `.prefab`、fgui 是 `.xml`）。`test_determinism.py` 断言 `entries` 参与清单比较。然后按规范路径完整跑一次 build，再跑 `check_determinism.py --full`。
- **完成定义 DoD**：`uv run psd2ui build psd/demo.psd --out artifacts/demo` 退出码 0，`acceptance.json` 八项中 7 项 `passed`、`fgui-open` 为 `manual`/`pending`（人工未确认时）；`check_determinism.py --full` 报告 `一致`。**此处是全链路唯一有权运行 `--full` 的位置**——此时三端已全部适配新 schema 且已集成，重放目录中的每个阶段都能与磁盘产物逐字节对上；各生成器切片内的确定性一律由各阶段自身的 `tests/*/test_determinism.py` 证明。
- **验证**：`uv run psd2ui build psd/demo.psd --out artifacts/demo && uv run python scripts/check_determinism.py artifacts/demo --full`

### T-07 记录 Agent Note

- **目标**：本轮验收扩展的决策留痕（设计 D-7、D-8、D-9）。
- **前置依赖**：T-06
- **范围**：`.mozi/knowledge/decisions/implemented/architecture/2026-09-10-psd2ui-pipeline-entry.md`
- **做法**：用 `mozi-agent-notes` 更新既有统一入口记录：新增「结构项一项三端各自结论」「可见性以渲染差异判定、DOM 断言不得代替」「入口进清单且值取自阶段报告」三条决策，以及「结构验收不等于视觉验收」这条边界声明与被否决替代做法。
- **完成定义 DoD**：`python3 .agents/skills/mozi-agent-notes/scripts/validate_agent_notes.py` 输出 `valid: .mozi/knowledge`。
- **验证**：`python3 .agents/skills/mozi-agent-notes/scripts/validate_agent_notes.py`
