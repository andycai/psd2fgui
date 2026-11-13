---
artifact_type: plan
feature_id: psd2ui-html
version: 5
status: derived
design: .mozi/work/artifacts/psd2ui/2026-09-10-psd2ui-html-design.md
design_version: 5
---

# 计划：HTML 链路

## 任务单元序列

### T-01 页面模型支持绘制层序

- **目标**：让模板能显式表达「装饰 < 控件 < 文字覆盖」三层层序（设计 D-5、契约 8）。
- **前置依赖**：无
- **范围**：`src/psd2ui/generate/html/structure.py`
- **做法**：在 `Page` 增加 `under_of(node_id) -> list[str]`（该节点 `type == "image"` 的子节点，保持树序）与 `over_of(node_id) -> list[str]`（其余子节点，保持树序）。`_assemble` 之外不新增全局状态；两个方法只做过滤，不排序。
- **完成定义 DoD**：对样本 `n000032`（input）`under_of` 返回 `["n000033"]`、`over_of` 返回 `["n000034", "n000035"]`；对 `n000012`（scrollview）`under_of` 返回其全部 3 个 image 子节点（`n000013`/`n000014`/`n000015`）、`over_of` 返回其余子节点。判定依据是**子节点类型**（设计契约 8），与该节点自身是不是组件无关。
- **验证**：`uv run pytest tests/html/test_generate.py -q -k "paint_split or under_of or over_of"`

### T-02 输入框模板改为三层层序

- **目标**：控件文字不再被装饰底板遮挡（设计 D-5、FRD REQ-11 / AC-11）。
- **前置依赖**：T-01
- **范围**：`src/psd2ui/templates/html/node/input.j2`
- **做法**：模板改为 `{{ node.under_markup }}<input class="field__control control" type="text" data-role="field-control" aria-label="{{ node.label }}" autocomplete="off" spellcheck="false">{{ node.over_markup }}{{ node.svg }}`（保持其余属性逐字不变）。
- **完成定义 DoD**：生成的 `html/demo/index.html` 中 `data-node="n000032"` 元素内，`<input class="field__control control"` 出现在 `data-node="n000033"` 之后、`data-node="n000034"` 之前；浏览器中该 input 的计算样式 `color` 为 `rgb(255, 255, 255)`（来自解析记录的 `#FFFFFF`）。
- **验证**：`uv run pytest tests/html/test_generate.py -q -k input`

### T-03 滑块模板加入填充元素

- **目标**：轨道显示与取值一致的填充（设计 D-6、契约 8、9 / FRD REQ-12）。
- **前置依赖**：T-01
- **范围**：`src/psd2ui/templates/html/node/slider.j2`
- **做法**：模板改为 `<div class="slider__hit control" ...></div>{{ node.track_markup }}<div class="slider__fill" data-role="slider-fill" aria-hidden="true"></div>{{ node.thumb_markup }}{{ node.rest_markup }}{{ node.svg }}`，保持 `slider__hit` 的属性逐字不变。
- **完成定义 DoD**：`html/demo/index.html` 中滑块节点内出现且仅出现一个 `data-role="slider-fill"`，其位置在 `data-role="slider-track"` 之后、`data-role="slider-thumb"` 之前。
- **验证**：`uv run pytest tests/html/test_generate.py -q -k slider`

### T-04 组装新标记变量

- **目标**：把层序与滑块切分送达模板（设计契约 8）。
- **前置依赖**：T-01、T-02、T-03
- **范围**：`src/psd2ui/generate/html/generator.py`
- **做法**：`_assemble` 中按 `page.under_of` / `page.over_of` 生成 `under_markup` / `over_markup`；滑块分支把 `parts["slider-track"]` / `parts["slider-thumb"]` 分别渲染为 `track_markup` / `thumb_markup`，其余子节点按树序渲染为 `rest_markup`。任一部件缺失时对应变量为 `render.Markup("")`。`children_markup` 保持现状不做改动。
- **完成定义 DoD**：上述四个变量在每个节点上都存在（无部件时为 `Markup("")`）；生成的 `index.html` 与改造前在非 input/slider 节点上逐字节相同。
- **验证**：`uv run pytest tests/html -q`

### T-05 填充元素的样式与派生件留痕

- **目标**：填充可见、不参与命中、且被如实标为派生件（设计 D-6、契约 9、10 / FRD REQ-12、REQ-13）。
- **前置依赖**：T-04
- **范围**：同 T-04，另含 `src/psd2ui/generate/html/style.py`、`src/psd2ui/templates/html/styles.css.j2`
- **做法**：**先加透明度前提检查（设计 D-6 v5 补充）**：对每个滑块的轨道资源，用 Pillow 读取 `03-assets` 记录指向的贴图，检查是否含非 255 的 alpha。若全部像素 alpha 均为 255，向 `report["warnings"]` 追加 `{"kind": "fill_without_translucency", "node": <滑块 id>, "resource": <资源 id>, "detail": "the track bitmap is fully opaque, so painting it twice cannot show progress"}`；Pillow 不可用或贴图缺失时把该项标为 `unverified`（写入同结构的 `warnings` 条目），**不得静默通过**。随后 `Relations` 增加 `slider_fills: list[dict]`，在每个 `kind == "slider"` 且 track/thumb 齐备的节点上追加 `{"root": 滑块选择器, "node": 滑块 id, "track": 轨道 id}`。`styles.css.j2` 新增通用规则 `.slider__fill { position: absolute; pointer-events: none; clip-path: inset(0 calc(100% - var(--slider-progress) * 100%) 0 0); }`，并按 `slider_fills` 循环输出每条的 `.node[data-node="<滑块>"] > [data-role="slider-fill"]` 规则，声明内容为「轨道相对滑块的 left/top/width/height」+「轨道的资源声明（调用既有的 `style.resource_declarations(轨道 resource)`）」。`generator.py` 在 `report` 中写 `"derived": sorted(..., key=node)`，条目形如 `{"name": "slider-fill", "node": <id>, "reason": "synthesised progress fill over the track bitmap; the document has no such layer"}`；无滑块时写空数组而非省略键。
- **完成定义 DoD**：`html/demo/styles.css` 中存在 `.slider__fill` 规则与不少于一条 `> [data-role="slider-fill"]` 规则；该规则含 `pointer-events: none` 与 `clip-path: inset(0 calc(100% - var(--slider-progress) * 100%) 0 0)`；`artifacts/demo/04-html/report.json` 的 `derived` 含恰好一条元素、`node` 为样本滑块 id；样本轨道贴图**不含** `fill_without_translucency` 告警（它确实含透明度，alpha 上限 153），而人造一张全不透明轨道贴图时该告警**必须**出现。
- **验证**：`uv run pytest tests/html/test_generate.py tests/html/test_report.py -q -k "slider or derived or translucency"`

### T-06 节点输出 data-name

- **目标**：页面使用组件树显示名（设计 D-7 / FRD REQ-14 / AC-14）。
- **前置依赖**：无
- **范围**：`src/psd2ui/templates/html/node/element.j2`、`src/psd2ui/generate/html/structure.py`
- **做法**：`Page.context` 增加 `"name": record.get("name", "")`；`element.j2` 在 `data-node` 之后输出 ` data-name="{{ node.name }}"`。`data-node` 与 `data-type` 的取值与位置不变。
- **完成定义 DoD**：`index.html` 中每个 `data-node` 元素都带非空 `data-name`；同一批次内 `data-name` 值互不相同；`data-name` 与 `02-classify/component-tree.json` 中同 id 的 `name` 相等。
- **验证**：`uv run pytest tests/html/test_generate.py -q -k "data_name or display_name"`

### T-07 新增交互可见性验收脚本

- **目标**：以用户可见的渲染结果判定输入可见与滑块填充（设计契约 11 / FRD AC-11、AC-12、AC-13）。
- **前置依赖**：T-02、T-05
- **范围**：新增 `tests/html/visibility_check.mjs`
- **做法**：按 `render_check.mjs` 的既有风格写：用 Playwright 的系统 Chrome 打开 `<dist>/index.html`；读取 `artifacts/demo/02-classify/component-tree.json` 定位 input 与 slider 节点。(1) 输入：聚焦控件，`evaluate` 写入 `value` 并派发 `input` 事件，等 400ms 截取该节点画面；再清空并等 400ms 截图；断言两次 sha256 不同。读该节点浮动标签对应的解析文本记录（`01-parse/text.json` 中 `data-role="input-float-label"` 那个节点的记录，它与 `_add_derived_properties` 写入控件规则的 `field_text` 同源），断言控件计算样式的 `font-size`（px，容差 1px）与 `color`（转 `#RRGGBB` 后比较）与记录一致。(2) 滑块：**禁止用布局宽度度量进度**——`clip-path` 不改变布局盒，`getBoundingClientRect().width` 在进度 0 与 1 下都是裁剪前的完整宽度（实测恒为 400px 不变），据此写的断言恒真或恒假。改用**逐列像素比对**：先把取值置 0 并截图作为基线，再取目标进度的同一区域截图，按列求最大通道差，把「最右侧差 > 2 的列」当作可见填充右边界，与 `aria-valuenow` 推算的期望边界比较（容差 2px）。断言：取值 0 时无任何列超标；按 `End` 后边界达轨道右缘；按 `Home` 后回到 0；鼠标从 20% 拖到 85% 后边界跟随。像素比对**不新增 Node 依赖**：`page.screenshot()` 取到 PNG 的 base64 后，把基线与目标两个 data URL 交回 `page.evaluate`，在页内用 `Image` + `canvas.getImageData`（浏览器原生解码）逐列求最大通道差并返回「最右侧超标列」。已实测确认本机 `tests/html/node_modules` 下**没有** `pngjs`，而 `chromium` 的 `page.screenshot` 只返回压缩字节，因此不能用「取字节直接比较」的简化做法。(3) 读 `04-html/report.json` 的 `derived`，断言样本滑块有 `slider-fill` 条目。控制台出现 error 即失败。
- **完成定义 DoD**：`node tests/html/visibility_check.mjs html/demo` 退出码 0 并打印每项结论；两条**负向验证**各自失败一次——(a) 把 `input.j2` 改回旧层序 → 以「输入文字不可见」失败；(b) 把填充规则的 `clip-path` 换成固定值 `inset(0 0 0 0)` → 以「取值 0 时不应存在填充边界」失败。
- **验证**：`node tests/html/visibility_check.mjs html/demo`

### T-08 生成期单测与报告断言

- **目标**：把层序、填充、命名、派生件钉进快速单测（不依赖浏览器）。
- **前置依赖**：T-05、T-06
- **范围**：新增 `tests/html/test_visibility.py`、修改 `tests/html/test_generate.py`
- **做法**：`test_generate.py` 增加：input 元素在 under 之后、over 之前；slider 中 fill 的位置在 track 与 thumb 之间；每个 `data-name` 非空且唯一；非 input/slider 节点标记未变。`test_visibility.py` 增加：`report["derived"]` 存在且为数组；有滑块时非空、无滑块时为空数组；`styles.css` 含填充规则的三个必需声明；轨道贴图透明度检查的三条分支（含透明度→无告警、全不透明→有告警、资源缺失→`unverified`）；脚本文件存在且可被 `node --check` 解析。
- **完成定义 DoD**：`uv run pytest tests/html/test_visibility.py tests/html/test_generate.py -q` 全绿；注释掉 `pointer-events: none`、或把透明度检查短路成「恒无告警」时，相应断言各自失败。
- **验证**：`uv run pytest tests/html/test_visibility.py tests/html/test_generate.py -q`

### T-09 适配 render_check 到单根组件树

- **目标**：既有浏览器验收在结构变化后仍有效（设计回归风险）。
- **前置依赖**：T-04
- **范围**：`tests/html/render_check.mjs`
- **做法**：`preorder()` 从 `tree.root` 出发（现为单元素）；`ORDER` 现在包含屏幕根，其几何断言与其它节点同法比对（屏幕根元素必须有 750×1334 的盒子）；`hitTesting` 的交互集合断言保持不变。
- **完成定义 DoD**：`node tests/html/render_check.mjs html/demo` 退出码 0，且 geometry 行报告的节点数为 51。
- **验证**：`node tests/html/render_check.mjs html/demo`

### T-10 重建产物并记录 Agent Note

- **目标**：规范路径产物与设计一致，决策留痕。
- **前置依赖**：T-07、T-08、T-09
- **范围**：`html/demo/`、`artifacts/demo/04-html/`、`.mozi/knowledge/decisions/implemented/architecture/2026-09-10-psd2ui-html-restoration.md`
- **做法**：`uv run psd2ui html --out artifacts/demo --dist html/demo` 重建；跑脚本三连；用 `mozi-agent-notes` 更新既有 HTML 记录：新增「控件三层层序」与「滑块填充为派生件」两条决策及其被否决替代做法（`z-index` 方案、换图方案、缩放方案）。
- **完成定义 DoD**：三条命令全部退出码 0；`html/demo` 与 `artifacts/demo/04-html/` 内容更新；`python3 .agents/skills/mozi-agent-notes/scripts/validate_agent_notes.py` 输出 `valid`。
- **验证**：`uv run psd2ui html --out artifacts/demo --dist html/demo && node tests/html/render_check.mjs html/demo && node tests/html/visibility_check.mjs html/demo`
