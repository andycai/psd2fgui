# 整屏真值：PSD 自带的合并图

来源：用户要求补 `PSDImage.topil()` 这一层真值，并把「只有 PS 才有真值」改成
「整屏真值免费、逐层真值要渲染器」，再拿一个界面做验证实验。

范围：`pyproject/src/psd2ui/uiir/fidelity.py`（新增）、`uiir/render.py`、
`uiir/document.py`、`commands/uiir.py`、`tests/uiir/`、`tests/html/screenshot.mjs`（新增）、
`docs/mozi/agent-notes/implemented/architecture/2026-10-27-fgui-zero-naming-p0.md`。

## 背景（实测，2026-10-27）

- `psd/demo.psd` 的 `has_preview()` 为真，`PSDImage.topil()` 直接解码出 750×1334 RGB 合并图，
  不需要 Photoshop，也不需要重合成。
- 同一文档 `topil()` 与 `composite(ignore_preview=True)`（psd-tools 重合成）逐像素不同：
  任意差异 30.5%，单通道差 >32 的占 3.8%。两者不是同一个东西，前者是 Photoshop 存盘结果。
- 既有「逐层」比较（`layer.numpy()` / `layer.composite()`）只能回答单层问题；
  整屏问题此前被表述成「需要 Photoshop 基准图」，这是错的。

## 判据

- c1：`--render` 写出 `render/reference.png`，其像素等于同一 PSD 的 `PSDImage.topil()`
  （带透明度的文档上等于 `topil()` 合成到白底后的 RGB，即与报告实际比较的像素相同；
  导出文件不再保留全透明像素的原始 RGB 字节）；`render/render.json` 记录 `reference`
  （`source=psd_preview`、`file`、`sha256`、`size`、`mode`、`source_mode`）。
- c2：没有合并预览的 PSD（`has_preview()==false`）不写 `reference.png`，`render.json` 的
  `reference` 为 `null`；另有 fixture 钉住，不静默。
- c3：`uiir --screen <界面名>=<png>`（或 `=psd_tools`）写出 `screen/<界面名>.json` 与
  `screen/<界面名>-diff.png`：逐节点给出 `assigned`、`differing`、`ratio`、`ratio_area`、
  `effects`；每个路径字段的基准写在 `bases` / `candidate.base` 里（`artifacts` =
  产物目录、`project` = 项目根、`none` = 无法给出可复现路径）；每个像素最多归一个区域，`sum(assigned)` 等于 `totals.covered`，
  `sum(differing) + totals.unattributed` 等于 `totals.differing`（差异守恒，
  嵌套盒子不会重复计数），并且逐行结果与一份独立实现（每区域一张掩码、按优先级先到先得）
  的复算一致（守恒式本身在任何归属结果下都成立，只作回归护栏）。等面积并列（组与它唯一的
  子层同框）归更深的层，子层不得被判成 `assigned=0`；被祖先隐藏的层、别的界面的层及别的
  界面的根组不参与归属。
- c4：尺寸不一致的候选截图被拒（退出码 1，消息含两侧尺寸），不缩放、不静默比对；
  `--screen` 的界面名不存在、格式不合 `name=path`、候选文件不存在或无法读取、颜色模式
  不受支持、每通道超过 8 位（含 Pillow 报成 `RGB` 的 16 位 RGB PNG 与 PPM）时退出码 2。
  以上判定全部发生在写盘之前：失败后输出目录不存在或保持加入前的状态——包括一轮
  `--render` 失败时不得删掉上一轮的 `screen/` 报告。
- c5：同一输入两次运行 `reference.png`、`screen/<界面名>.json` 与 `-diff.png` 逐字节相同；
  只做比对的一轮把真值写在 `screen/`，不覆盖 `--render` 拥有的 `render/`。
- c6：验证实验（`psd/demo.psd` 一个界面，HTML 产物按设计分辨率 750×1334 截图）能产出报告，
  差异排名前列的节点携带样式（`gradient_overlay`/`bevel_emboss`/`inner_glow`/`outer_glow`/
  `drop_shadow`），据此能点名丢掉的样式；同一方法用 `psd_tools` 候选时，热点落在
  §1.3 已知不绘制的样式层上（可核对答案）。
- c7：项目知识把口径从「只有 PS 有真值」改成「整屏真值免费（PSD 自带合并图）、
  逐层真值要渲染器」，并说明整屏比对与基线 A/B 的分工；`uv run pytest tests/uiir -q` 全绿。
