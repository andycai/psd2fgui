---
artifact_type: design
feature_id: psd2ui-html
version: 5
status: approved
approved_at: 2026-09-11T16:55:00+08:00
frd: .mozi/work/artifacts/psd2ui/2026-09-10-psd2ui-html-frd.md
frd_version: 2
depends_on: [psd2ui-core, psd2ui-classify, psd2ui-assets]
allowed_paths:
  - src/psd2ui/generate/__init__.py
  - src/psd2ui/generate/html/
  - src/psd2ui/templates/html/
  - src/psd2ui/commands/html.py
  - tests/html/
  - html/demo/
  - artifacts/demo/04-html/
verification:
  - uv run pytest tests/html -q
  - uv run psd2ui html --out artifacts/demo --dist html/demo
  - node tests/html/render_check.mjs html/demo
  - node tests/html/visibility_check.mjs html/demo
---

# 设计：HTML 链路

## 上游引用

- FRD：`.mozi/work/artifacts/psd2ui/2026-09-10-psd2ui-html-frd.md` v2
- 切片标识：`psd2ui-html`（`depends_on: [psd2ui-core, psd2ui-classify, psd2ui-assets]`）

本设计在 v3 基础上增加三件事：控件与装饰图层的绘制顺序（D-5）、滑块进度填充（D-6）、节点可读标识（D-7）。v1–v3 的决策（D-1 至 D-4）不变。

## 架构决策

### D-1 模板驱动，生成器不含内联字符串

不变。结构、样式与脚本分别来自 `templates/html/` 下的 `.j2`。

### D-2 图层样式映射为可测试的规则库

不变。

### D-3 坐标 1:1 绝对定位

不变。

### D-4 字体缺失按映射回退并留痕

不变。

### D-5 控件绘制的层序由模板结构决定，不用逐点样式补丁

**问题（实测复现）**：输入框控件工作正常——点击可聚焦、`value` 可写入、`is-focus`/`is-filled` 状态类正确、`activeElement` 就是控件——但**使用者一个字都看不见**。同一聚焦状态下「有内容」与「无内容」两次渲染的截图 sha256 完全相同。

**根因**：`node/input.j2` 把 `<input>` 作为**第一个**子元素输出，而字段的装饰底板（`n000033`，452×60 全不透明位图）是它的**后继兄弟**。两者都是 `position: absolute`、`z-index: auto`，因此底板按 DOM 顺序后绘制，把整块文字盖住。

**决策**：把「控件元素画在哪一层」变成模板的显式结构，页面模型为一类控件产出两个子元素序列：

- `under_markup`：绘制在控件元素**之前**的子元素——带位图的装饰层。
- `over_markup`：绘制在控件元素**之后**的子元素——文字覆盖层（浮标签、占位符）。

`input.j2` 改为 `{{ node.under_markup }}<input …>{{ node.over_markup }}{{ node.svg }}`。

页面模型对每个控件计算这两个序列：`under` 取该节点的 `image` 类型子节点，`over` 取其余子节点；其它控件的模板不引用这两个变量，行为与 v3 完全一致（`children_markup` 保持不变，继续供现有模板使用）。

**为什么不给控件加 `z-index`**：`z-index` 会把控件抬到**全部**兄弟之上，包括浮标签与占位符，于是浮标签被压在控件下方——问题只是从「文字被底板盖住」变成「标签被控件盖住」。真正要表达的是**三层层序**（装饰 < 控件 < 文字覆盖），只有显式的层序才能同时满足两者。而这一层序是同类控件共有的结构性成因，逐点修补会在下一个「自带文本的控件」上复现。

**被否决的替代做法**：

1. **给 `.field__control` 加 `z-index`**：见上，会把标签一起盖住。
2. **给字段底板加低 `z-index`**：把问题从「控件的层序」挪成「底板的层序」，每遇到一个新的底板图层都要再补一次，且没有回答「控件应在哪一层」。
3. **删掉会被覆盖的装饰层**：会丢掉设计稿的视觉内容，违反 REQ-1/REQ-3。

### D-6 滑块进度填充是派生合成元素，复用轨道资源并按进度裁剪

**问题（实测复现）**：拖动滑块后 `aria-valuenow=85`、滑块位移 357px，但消费 `--slider-progress` 的 CSS 规则数为 **0**——没有任何视觉元素读取这个值，轨道外观恒定不变。

**决策**：为滑块新增一个**派生**填充元素，复用轨道的位图与拉伸设置，按当前取值裁剪：

- 模板在轨道与滑块之间插入 `<div class="slider__fill" data-role="slider-fill" aria-hidden="true"></div>`。
- 样式由生成器按轨道节点的几何与资源产出，裁剪为
  `clip-path: inset(0 calc(100% - var(--slider-progress) * 100%) 0 0)`。
- 取值 0 时填充宽度为 0，取值 1 时铺满整条轨道，与 AC-12 的两个边界一致。
- `pointer-events: none` 是**必须的**：填充覆盖轨道中部，若参与命中测试，`pointerdown` 会落在填充而不是 `.slider__hit` 上，拖动与键盘都会失效。

轨道与滑块的绘制顺序沿用解析结果的树顺序（轨道在前、滑块在后），填充插在两者之间，因此填充不会盖住滑块。

**显式前提（v5 补充）：该机制要求轨道贴图含透明度。** 填充与轨道是同一张位图叠画两次，可见差异来自半透明像素被叠加——实测样本轨道贴图 `r000008.png` 的 alpha 上限为 153、全部 10896 像素非不透明，进度 0 与 1 的差异均值为 44.94/255，清晰可见。但若换成 alpha 恒为 255 的不透明轨道贴图，同一实现会产生**零**像素差异且**没有任何检查会发现**（实测对照组：同一贴图叠画的差异均值 44.94，而「压暗未填充段」的替代做法差异为 0.00）。因此生成器必须在生成期检查轨道贴图是否含透明度，并在不含时向报告写入显式告警，而不是让功能静默失效。

**设计稿中没有这个图层**，因此它必须在生成报告中以派生件列出（AC-13），与解析结果区分。UGUI 与 FairyGUI 侧用各自原生滑块填充机制表达同一语义，不生成同样的合成元素。

**被否决的替代做法**：

1. **给轨道换一张「已填充」位图**：设计稿没有第二张图，凭猜测生成一张等于伪造解析结果。
2. **只改滑块颜色/尺寸表示进度**：偏离设计稿的外观，且不满足「轨道显示已填充比例」。
3. **用 `width` 直接缩放轨道位图**：会把九宫格边角一起压扁，违反 AC-4；`clip-path` 是裁剪而不是缩放，边框宽度不变。

### D-7 节点可读标识与组件树显示名一致

组件树（classify 契约 2）已为每个节点给出文档级唯一的 `name`。页面在每个节点元素上输出 `data-name`，与 `data-node`（内部 id，几何断言与交互脚本仍按它定位）并存。

**不使用显示名替换 `data-node`**：`data-node` 是三端几何比对与脚本定位的稳定键，改成显示名会让「分类结果变了名字」与「节点变了」无法区分。显示名是给人看的，id 是给程序用的，两者各司其职。

## 接口 / 数据 / 行为契约

### 契约 1：CLI

(`uv run psd2ui html --out <dir> --dist <dir>`) 不变。

### 契约 2：产物结构

`index.html`、`styles.css`、`app.js`、`assets/*.png` 不变。

### 契约 3：九宫格拉伸

不变。

### 契约 4：交互清单（`app.js` 必须实现的行为）

不变。滑块仍以 `--slider-progress` 承载取值；本版起该值**有了消费方**（填充）。

### 契约 5：验收挂钩

不变（`render_check.mjs` 继续负责几何、命中、机制、图层样式、九宫格与控制台）。

### 契约 6：确定性

不变。

### 契约 7：节点元素的属性

`node/element.j2` 输出的每个节点元素除 `data-node` / `data-type` 外，新增：

- `data-name="<组件树 name>"`（AC-14）。

### 契约 8：绘制层序

| 变量 | 内容 | 使用方 |
|---|---|---|
| `children_markup` | 全部子元素（v3 行为） | 除 input/slider 外的全部模板 |
| `under_markup` | `type == "image"` 的子元素 | `node/input.j2` |
| `over_markup` | 其余子元素 | `node/input.j2` |
| `track_markup` / `thumb_markup` | `parts["slider-track"]` / `parts["slider-thumb"]` 的标记 | `node/slider.j2` |
| `rest_markup` | 除 track/thumb 外的子元素 | `node/slider.j2` |

任一部件缺失时对应变量为空串，模板照常渲染（不抛错）。

### 契约 9：滑块填充

- 元素：`.node[data-node="<slider>"] > [data-role="slider-fill"]`，插入位置在 track 与 thumb 之间。
- 声明（由生成器按轨道节点产出，与轨道节点自己的规则同源）：
  - `left` / `top` / `width` / `height`：轨道节点相对滑块节点的几何；
  - 轨道的资源声明（`background-*` 或 `border-image-*`，与轨道规则完全一致）；
  - `clip-path: inset(0 calc(100% - var(--slider-progress) * 100%) 0 0)`；
  - `pointer-events: none`。
- 不新增任何 JavaScript：`--slider-progress` 已由现有滑块行为写入根节点，填充通过继承读取。

### 契约 10：派生件留痕（`04-html/report.json`）

新增 `derived` 数组：

```json
"derived": [
  {"name": "slider-fill", "node": "n000017", "reason": "synthesised progress fill over the track bitmap; the document has no such layer"}
]
```

按 `node` 排序。没有滑块时为空数组（不是缺键）。

### 契约 11：交互可见性验收（`tests/html/visibility_check.mjs`）

新增脚本，用系统 Chrome 跑，断言**用户可见的渲染结果**：

| 断言 | 依据 |
|---|---|
| 输入框：同一聚焦状态下，有内容与无内容两次裁剪截图必须存在像素差异 | AC-11 |
| 输入框：控件计算样式中的字体族/字号/颜色与组件树该节点的 `field_text` 记录一致 | AC-11 |
| 滑块：取值 0 时，填充区域内不存在任何与轨道不同之处（逐列差异上限为 0） | AC-12 |
| 滑块：拖拽到约 80% 后，逐列差异的最右边界与 `aria-valuenow` 推算出的比例一致（容差 2px） | AC-12 |
| 滑块：`End` 键后最右边界达到轨道右缘；`Home` 键后回到无差异 | AC-12 |
| 滑块：不存在「可见填充宽度」这类布局量断言（见下） | AC-12 |
| 报告：`derived` 中列出了该滑块的 `slider-fill` | AC-13 |

**度量方式（v5 修订，必读）**：`clip-path` **不改变布局盒**——实测在进度 0 / 0.25 / 0.5 / 0.8 / 1 下，`getBoundingClientRect().width`（以及 Playwright 的 `boundingBox().width`）恒为裁剪前的完整宽度 400px，只有 `getComputedStyle(el).clipPath` 随之变化（Chrome 解析为 `inset(0px 20% 0px 0px)` 这类值）。因此**禁止**用填充元素的宽度度量进度：那样的断言要么恒真要么恒假，无法判定。

判定一律走**逐列像素比对**：以进度 0 的轨道截图为基线，取目标进度的截图，逐列计算最大通道差，最右侧超过阈值（>2/255）的列即为可见填充边界；再与 `aria-valuenow` 推算的期望边界比较。

该脚本归本切片所有（与 `render_check.mjs` 同一目录、同一 Playwright 安装），由验收切片作为验收项调用。

## 文件地图

| 文件 | 变更 | 职责 |
|---|---|---|
| `src/psd2ui/templates/html/node/input.j2` | 修改 | 控件置于 `under_markup` 之后、`over_markup` 之前（D-5） |
| `src/psd2ui/templates/html/node/slider.j2` | 修改 | track → fill → thumb → rest 的绘制顺序（D-6） |
| `src/psd2ui/templates/html/node/element.j2` | 修改 | 输出 `data-name`（契约 7） |
| `src/psd2ui/templates/html/styles.css.j2` | 修改 | 滑块填充的通用声明（`.slider__fill`）；按滑块输出填充规则（契约 9） |
| `src/psd2ui/generate/html/structure.py` | 修改 | `paint_split`（under/over）与 slider 部件切分 |
| `src/psd2ui/generate/html/generator.py` | 修改 | 组装新标记变量；收集滑块填充并交给样式模板；写 `derived` |
| `src/psd2ui/generate/html/interactions.py` | 修改 | 暴露滑块填充所需的轨道几何（`slider_fills` 集合） |
| `src/psd2ui/generate/html/style.py` | 修改 | 填充规则复用轨道的资源声明（契约 9） |
| `tests/html/visibility_check.mjs` | 新增 | 交互可见性验收脚本（契约 11） |
| `tests/html/test_visibility.py` | 新增 | 脚本可执行、报告含 `derived`、填充声明存在 |
| `tests/html/render_check.mjs` | 修改 | 适配单根组件树；保留既有六类断言 |
| `tests/html/test_generate.py` | 修改 | 层序、填充元素、`data-name` 的生成期断言 |
| `html/demo/`、`artifacts/demo/04-html/` | 重建 | 产物与报告 |

## 执行边界

- `depends_on: [psd2ui-core, psd2ui-classify, psd2ui-assets]`（沿用既有依赖）
- `allowed_paths`：见 front matter。**不含** `01-parse/`、`02-classify/`、`03-assets/` 的产物路径，也不含验收切片的路径。
- `verification`：见 front matter。

## 需求与验收映射

| 需求 | 验收 | 契约 | 路径 | 验证命令 |
|---|---|---|---|---|
| REQ-1~REQ-10 | AC-1~AC-10 | 1–6 | `generate/html/`、`templates/html/` | `pytest tests/html`、`render_check.mjs` |
| REQ-11 控件文字可见 | AC-11 | 7、8、11 | `node/input.j2`、`structure.py`、`visibility_check.mjs` | `node tests/html/visibility_check.mjs html/demo` |
| REQ-12 滑块进度反馈 | AC-12 | 9、11 | `node/slider.j2`、`style.py`、`app.js.j2`（只读） | 同上 |
| REQ-13 派生件标注 | AC-13 | 10 | `generator.py` | `pytest tests/html/test_visibility.py` |
| REQ-14 显示名沿用 | AC-14 | 7 | `node/element.j2` | `pytest tests/html/test_generate.py` |

## 回归风险

| 风险 | 观察方式 |
|---|---|
| 层序调整改变既有节点的绘制位置，触发几何或视觉回归 | `render_check.mjs` 的几何/命中/图层样式断言 + `visibility_check.mjs` 的像素比对 |
| 填充元素参与命中测试导致滑块拖不动 | `render_check.mjs` 的命中断言 + `visibility_check.mjs` 的拖拽断言 |
| 组件树 schema 递增为 `/2` 后 `render_check.mjs` 读到旧结构 | 两个脚本都直接读 `artifacts/demo/02-classify/component-tree.json`；`render_check.mjs` 随之更新 |
| 单根包装层改变 DOM 深度 | `render_check.mjs` 逐节点按 `data-node` 比对绝对几何，多一层包装不应产生偏差 |
| 填充裁剪改变九宫格边框宽度 | `render_check.mjs` 的九宫格断言（裁剪不缩放，边框宽度不变） |
| 派生件被误记为解析结果 | 契约 10 + `test_visibility.py` |
