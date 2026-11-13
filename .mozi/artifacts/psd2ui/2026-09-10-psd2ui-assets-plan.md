---
artifact_type: plan
feature_id: psd2ui-assets
version: 3
status: derived
design: .mozi/work/artifacts/psd2ui/2026-09-10-psd2ui-assets-design.md
design_version: 3
---

# 计划：图片资源导出、去重与九宫格

## 任务单元序列

### T-01 实现图层到 PNG 的确定性导出

- **目标**：把需位图保真的图层导出为尺寸与 bbox 一致的 PNG。
- **前置依赖**：无（依赖 core 切片已交付的 IR 产物）
- **范围**：`src/psd2ui/assets/__init__.py`、`src/psd2ui/assets/export.py`、`tests/assets/test_export.py`
- **做法**：读 `01-parse/layers.json` 与像素数据；把 `layer.numpy()` 的 0..1 值域先乘 255 再转 uint8；用图像库写出 PNG，显式不写任何文本元数据块，使用固定压缩参数；文件名以资源标识命名（`<rid>.png`），资源标识按节点序确定性分配。
- **完成定义 DoD**：样本中 `Logo.img` 导出为 491×82、`Mark.img.mark` 导出为 41×61；同一输入两次导出文件字节相同。
- **验证**：`uv run pytest tests/assets/test_export.py -q`；期望尺寸与字节一致断言通过。

### T-02 实现像素级完全一致去重

- **目标**：内容逐像素相同的图层只导出一份。
- **前置依赖**：T-01
- **范围**：`src/psd2ui/assets/dedup.py`、`tests/assets/test_dedup_pixel.py`
- **做法**：对候选图层计算像素内容的 SHA256；哈希相同者归为同一资源；按契约 3 的 `groups` 结构记录，`basis` 置为 `pixel_identical`，`evidence` 写入内容哈希与像素数。
- **完成定义 DoD**：注入两个像素完全相同的图层后，二者被归入同一分组且输出目录只存在一份 PNG；`dedup.json` 中该分组的 `basis` 为 `pixel_identical`。
- **验证**：`uv run pytest tests/assets/test_dedup_pixel.py -q`；期望分组与文件计数断言通过。

### T-03 实现九宫格恒定带检测

- **目标**：检测可拉伸区域并按契约 2 输出 `border` 与置信度。
- **前置依赖**：T-01
- **范围**：`src/psd2ui/assets/nineslice.py`、`tests/assets/test_nineslice.py`
- **做法**：分别扫描四边的行与列，允许容差判定像素是否在整条线上恒定，恒定带宽度为候选 `border`；施加三条约束——每边不超过该方向尺寸的一半、四角区域必须非恒定、中间可拉伸区必须大于 1 像素；全部满足则 `stretchable` 为 true 并给出置信度，否则 `stretchable` 为 false 且 `border` 为 null。`border` 顺序固定为 `[left, bottom, right, top]`。
- **完成定义 DoD**：对 `Common/VbarBG.sliced`（20×20）检出可拉伸且 `border` 各边不超过 10；对构造的渐变边缘样本 `stretchable` 为 false。
- **验证**：`uv run pytest tests/assets/test_nineslice.py -q`；期望检测与三条约束断言通过。

### T-04 实现低置信九宫格回退

- **目标**：置信度不足时不输出 border，退回整体拉伸。
- **前置依赖**：T-03
- **范围**：`src/psd2ui/assets/nineslice.py`、`tests/assets/test_fallback.py`
- **做法**：设定九宫格置信度阈值（0.6）；低于阈值时将 `stretchable` 置 false、`border` 置 null，并把回退事实记入资源记录的可选字段 `stretch_fallback_reason`；阈值来源与规则一并写入常量并在测试中断言引用处唯一。
- **完成定义 DoD**：构造一个边缘非恒定但近似恒定的样本，其 `stretchable` 为 false 且 `border` 为 null；样本中真实九宫格资源不受影响仍为 true。
- **验证**：`uv run pytest tests/assets/test_fallback.py -q`；期望回退与不误伤两类断言通过。

### T-05 实现九宫格归一化指纹

- **目标**：构造能识别「像素不同但同源」的资源身份。
- **前置依赖**：T-03
- **范围**：`src/psd2ui/assets/dedup.py`、`tests/assets/test_fingerprint.py`
- **做法**：对可拉伸资源，按检测所得 `border` 把图像划分为九宫格；**只对四角区域与四边区域的内容计算哈希**，忽略中间可拉伸区；同时记录各边 `border` 与该方向尺寸的比值；指纹为 (角区哈希, 边区哈希, border 比值四元组)。不可拉伸资源不出指纹。
- **完成定义 DoD**：把 20×20 的滚动条底图与同资源的 20×200 拉伸实例放在一起时，二者指纹相同；同时断言 30×341 的深灰实例与 450×341 的绿色面板**不得**与主图指纹相同。
- **验证**：`uv run pytest tests/assets/test_fingerprint.py -q`；期望两真实用例指纹相同断言通过。

### T-06 实现拉伸感知合并与使用点分离

- **目标**：同源资源只导一份源图，各处记录目标尺寸与拉伸模式。
- **前置依赖**：T-02、T-05
- **范围**：`src/psd2ui/assets/dedup.py`、`src/psd2ui/assets/record.py`、`tests/assets/test_dedup_nineslice.py`
- **做法**：先做像素级精确匹配，未命中者进入九宫格指纹匹配；命中者合并为同一资源，`basis` 置 `nine_slice_fingerprint`，`evidence` 写入角区哈希与 border 比值；按契约 2 的 `usages` 为每个引用节点记录 `target_bbox`、`resource` 与 `stretch_mode`（可拉伸者为 `nine_slice`，否则 `simple`）。合并逻辑**不得读取图层名**；标注模式下的 `ref ` 前缀仅可写入 `evidence` 作为佐证，不作必要条件。
- **完成定义 DoD**：样本输出中，20×20 的滚动条底图与其 20×200 拉伸实例归为同一资源且只存在一份 PNG；两处 `usages` 的 `target_bbox` 分别为 20×20 与 20×200，`stretch_mode` 均为 `nine_slice`；且 30×341 的灰色实例与 450×341 的绿色面板各自独立成资源。
- **验证**：`uv run pytest tests/assets/test_dedup_nineslice.py -q`；期望合并、文件计数与两处使用点断言通过。

### T-07 实现可选感知哈希去重

- **目标**：提供默认关闭的相似度去重。
- **前置依赖**：T-02
- **范围**：`src/psd2ui/assets/phash.py`、`tests/assets/test_phash.py`
- **做法**：实现感知哈希计算与汉明距离比较；仅在 `--enable-phash` 时启用，阈值由 `--phash-threshold` 指定（默认 0.98）；命中者合并且 `basis` 置 `phash`，`evidence` 写入两图哈希与相似度。
- **完成定义 DoD**：不加开关时 `phash.py` 不被调用且无 `basis: phash` 的分组；加开关后对构造的近似图产生 `phash` 分组。若样本中无近似图，则断言开关启用后仍不产生误合并。
- **验证**：`uv run pytest tests/assets/test_phash.py -q`；期望开关行为与无误合并断言通过。

### T-08 实现记录写出与 CLI 接线

- **目标**：落盘 `slice.json` 与 `dedup.json` 并接出 `assets` 子命令。
- **前置依赖**：T-04、T-06、T-07
- **范围**：`src/psd2ui/assets/record.py`、`src/psd2ui/commands/assets.py`、`tests/assets/test_record.py`
- **做法**：按契约 2 写 `03-assets/slice.json`（`resources` 与 `usages`），按契约 3 写 `03-assets/dedup.json`（`groups` 与 `stats`）；`stats` 记录候选节点数、导出资源数与合并数；新建 `commands/assets.py` 实现 `register(subparsers)` 注册 `assets` 子命令，接受 `--out`、`--enable-phash`、`--phash-threshold`（**不修改 `cli.py` 框架**）；结束时调用 `manifest.write_stage` 写本阶段报告并调用 `manifest.aggregate` 刷新清单。分组与使用点按节点序排列。
- **完成定义 DoD**：运行后 `03-assets/` 下含 PNG 与两份 JSON；`stats` 中 `resources_exported` 小于 `nodes_considered`（样本存在可合并项）。
- **验证**：`uv run psd2ui assets --out artifacts/demo`；期望退出码 0 且两份 JSON 齐备。

### T-09 确定性验证

- **目标**：保证资源产物可重复。
- **前置依赖**：T-08
- **范围**：`tests/assets/test_determinism.py`
- **做法**：连续执行两次 `assets` 阶段，比对 `03-assets/` 下全部文件（含 `stage.json`）与 `manifest.json` 的 SHA256；任一不同即失败并打印差异文件名。
- **完成定义 DoD**：两次运行全部文件哈希一致。
- **验证**：`uv run pytest tests/assets/test_determinism.py -q`；期望哈希一致断言通过。
