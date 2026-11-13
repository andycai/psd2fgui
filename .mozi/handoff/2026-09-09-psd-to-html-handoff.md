# 交接：解析 demo.psd 并生成 HTML 界面

## 任务

**主任务（已完成）**：解析仓库根目录的 `demo.psd`，识别其中的界面元素，并生成一个 HTML 页面到当前目录的 `html/` 中。页面需体现设计稿里的按钮、下拉框、slider、滚动视窗、复选框，以及文字效果（投影、描边、内发光、斜面浮雕、外发光、渐变叠加）。

**项目主线（未开始）**：见 `.mozi/knowledge/rules/ARCHITECTURE.md` —— 解析 PSD 后**同时**生成 Unity UGUI 界面、FairyGUI UI 工程界面和 HTML 界面；要求无需对 PSD 图层做任何标注即可自动判别所有组件，且相同图片自动复用、不生成冗余副本。本次只完成了 **HTML 这一条链路**，UGUI 与 FairyGUI 链路尚未触及，图片去重机制也未实现。

会话开始时没有提供计划文档或调研文档，任务为一次性直接执行。

## 恢复摘要

- **当前状态**：已完成（HTML 产物已生成并通过浏览器实测验证）
- **已完成**：
  - 解析 `demo.psd`（750×1334，RGB，50 个图层），提取完整图层树、精确 bbox、文字引擎数据（字体/字号/颜色/字距）与图层样式参数（投影角度距离、描边宽度、发光尺寸、斜面浮雕、渐变 stops）
  - 生成 3 个源文件 + 2 个从 PSD 导出的图片资源到 `html/`
  - 用 Playwright + 系统 Chrome 实测全部交互（Toggle、输入框浮动标签、下拉框、复选框、slider 拖拽/键盘、双滚动条同步、按钮、Toast），无控制台报错
  - 修复 2 个实测发现的真实缺陷（见「近期改动」）
- **阻塞原因**：无
- **下一步动作**：按 `AGENTS.md` 的 Agent Note 约定，为本次非平凡变更补一份 `implemented/feature` Agent Note（当前缺失），并在其中记录 `artifacts/` 目录约定与 `html/` 输出位置不一致的问题

## 关键参考

- `.mozi/knowledge/rules/ARCHITECTURE.md` —— 项目主线目标（PSD → UGUI + FairyGUI + HTML，自动识别组件、图片去重），是判断后续工作范围的唯一权威依据
- `.mozi/knowledge/README.md` —— 知识路由与加载合同
- `html/index.html`、`html/styles.css`、`html/app.js` —— 本次全部产物，结构即设计还原的坐标映射

## 近期改动

全部为新增，无既有文件被修改（仓库无 git，无法给出提交引用）：

- `html/index.html:1-298` —— 页面结构。750×1334 舞台按 PSD 绝对坐标定位；6 个文字特效各用内联 SVG filter 还原（`fx--shadow`/`fx--outline`/`fx--innerglow`/`fx--bevel`/`fx--glow`/`fx--gradient`，见 :23-119）
- `html/styles.css:1-671` —— 全部样式与交互态
- `html/app.js:1-282` —— 交互逻辑
- `html/assets/logo.png`、`html/assets/hand.png` —— 由 PSD 像素图层直接导出

两个关键缺陷修复，后续做同类还原时必看：

- `html/styles.css:559-563` —— `.buttons` 容器用 `position:absolute; inset:0` 铺满舞台，导致**拦截了整页所有点击**（Playwright 报 `intercepts pointer events`）。修复为容器 `pointer-events:none` + 按钮自身 `pointer-events:auto`
- `html/index.html:268` + `html/styles.css:597-609` —— 金色按钮文字渐变叠加最初完全不可见。根因是 SVG `linearGradient` 默认 `objectBoundingBox` 单位在字形框上会塌缩；必须用 `gradientUnits="userSpaceOnUse"` 显式指定 y1/y2，并把色带比例按 PSD 合成图实测值映射到字形框（26px 高）

其他行为约定：`html/index.html:170` 下拉框默认带 `is-open`，与设计稿的展开状态一致。

## 产物

按顺序阅读即可恢复工作：

1. `html/index.html` —— 结构、SVG 特效、组件 id
2. `html/styles.css` —— 坐标与配色（变量集中在 `:root`）、交互态
3. `html/app.js` —— 交互实现，含自定义滚动条同步与舞台自适应缩放
4. `html/assets/logo.png`、`html/assets/hand.png`

渲染对比结论（左侧 PSD 原始合成、右侧页面渲染）显示布局、配色与文字效果基本一致；金色按钮文字的字形框实测为 162×25，对应 PSD 的 164×26。

## 待办事项与后续步骤

1. **补 Agent Note**（`AGENTS.md` 硬约束）：本次为非平凡变更，必须新增至少一份 `implemented/feature` Note，记录 PSD 解析管线、组件识别与文字特效还原方案的决策依据与备选方案。用 `mozi-agent-notes` 落地。
2. **澄清输出目录约定**：仓库已有 `artifacts/{psd,html,ugui,fgui,output}/` 五个空目录，但本次 HTML 按用户明确指令写到了仓库根 `html/`。需与用户确认最终约定，避免两套位置并存。
3. **实现 UGUI 链路**：生成 Unity UGUI 界面（含 9-slice、滚动视图、Toggle/Button/Slider 组件映射）。
4. **实现 FairyGUI 链路**：生成 FairyGUI UI 工程。
5. **实现图片去重**：本次 logo/hand 各自独立导出，尚未做相同图片自动复用。
6. **实现无标注组件自动识别**：本次依赖图层命名（`.btn`/`.sv`/`.sld`/`.tg`/`.ipt`/`.dpd` 等后缀）判断组件类型，与 ARCHITECTURE.md 要求的「不需要对 PSD 图层做任何标注」存在差距，需要改为按几何与样式特征判别。

## 其他说明

**PSD 解析的可用路径**（本次踩过坑，直接复用）：

- `psd_tools` 需要额外安装 `scipy` 才能 `composite()`（渐变填充会报 ImportError）；系统 python 有 PEP 668 限制，需建 venv 或 `--break-system-packages`
- 文字样式不在 `layer.text_type`，而在 `layer.tagged_blocks.get_data(Tag.TYPE_TOOL_OBJECT_SETTING).text_data[b'EngineData'].value`，其中 `EngineDict.StyleRun.RunArray[].StyleSheet.StyleSheetData` 含 Font/FontSize/FillColor/Tracking，字体名在 `ResourceDict.FontSet`
- 图层样式用 `layer.effects`（DropShadow/Stroke/InnerGlow/BevelEmboss/GradientOverlay），渐变 stops 在 `effect.descriptor[b'Grad'][b'Clrs']`
- `layer.numpy()` 返回 **float32 0..1**，不是 0-255（本次因此一度误判图层为「透明」）
- macOS 上 `sips -s format png demo.psd` 可快速拿到合成预览图，比 psd-tools 更快且无依赖

**验证方式**：`chromium.launch({ channel: 'chrome' })` 复用系统 Chrome，避免下载 Playwright 自带浏览器；截图用 `--headless --screenshot` 或 Playwright `page.screenshot()`。

**设计稿关键事实**：750×1334；背景 `#398CBF`；文字主色 `#FFC087`、字体 Impact 66.67px；蓝色按钮 `#00C8D5`、金色按钮 `#FFCC00`、装饰圆环 `#00DE3F`；面板 `rgba(166,210,117,0.5)`；输入框/下拉 `#1B5585 → #277ABF` 纵向渐变，边框 `#50ACF9`；slider 轨道 `#416377`、边框 `#B0CA63`、填充 `#4BBF68`。

**环境**：仓库无 git（`git status` 报 not a repository），无法提交；本次临时安装的 `node_modules` 与 venv 已清理，仅保留最终产物。
