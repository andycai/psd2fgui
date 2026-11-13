# bug-fix 交付证据：调整层/填充层被当成图片导出

候选：`3b62eca`（worktree `/tmp/mozi-bugfix`）
基点：`85074e8`
来源：`2026-10-27-fgui-p0-evidence.md` 的「附带发现」——P0 范围内只记录、不修改的既有缺陷。

## 缺陷一句话

调整层与填充层没有自己的像素通道，却被当成普通图片走像素路径：`numpy()` 返回 `None`，
下游 `None * 255` 抛 `TypeError`；清单里 `degraded_nodes` 为空，静默失败。

## 根因

`parse/degrade.py` 判的是 `layer.kind == "adjustment"`。psd-tools 的 `kind` 取**子类名**
（`invert`、`curves`、`solidcolorfill`…），所以该分支从写下起就是死代码，
`ADJUSTMENT_LAYER` 常量从未被返回。

之所以一直没被发现：既有单测用 `_stub(kind="adjustment")` 断言同一假设——**桩与实现犯同一个错**。

## 实测（修复前后对比）

| 形态 | 旧代码 | 新代码 |
| --- | --- | --- |
| 调整层（带残余像素通道） | `detect() → None`，导出**陈旧像素** | `adjustment_layer`，留痕 |
| 调整层（剥空通道，PS 真正写出的形态） | `detect() → None`，`run_parse` 抛 `TypeError` | `adjustment_layer`，`run_parse` exit 0 |
| 填充层（同上） | 同上 | `fill_layer`，留痕 |

## 修复过程中暴露的连带缺陷

1. **同类第二形态**：`FillLayer`（`solidcolorfill`/`patternfill`/`gradientfill`）同样受害。
   已补 `FILL_LAYER` 原因码。
2. **崩溃只是后移**：只改判据后，`run_parse` 过了，但 03-assets 抛
   `layer nX has pixels (32,32,4) but a bbox of 0x0`。原因：降级位图是整幅画布的 composite，
   而调整层没有自己的记录矩形。修复：`LayerNode.bbox` 成为唯一出口（payload / export /
   像素特征全部改读它），降级节点写入位图实际覆盖的范围。
3. **必须写明的限制**（两类图层的失败方式**不同**，各自实测）：
   - 调整层 → 整幅**透明**位图（`alpha.max() == 0`）：`rasterize()` 只合成图层自身，
     没有 backdrop 可供其效果作用。
   - 填充层 → 整幅**不透明**纯色位图（`alpha.max() == 255`，RGB 即填充色）：
     psd-tools 以 `shape=ones` 合成该填充。
   两者都会照常进入 03-assets 的图片集合，所以「已降级」不等于「已跳过」。
   降级买到的是「不崩溃且留痕」，不是「视觉正确」；真实处置是让美术合并/烘焙
   （新链路 `uiir` 直接报 `EFFECT_UNSUPPORTED`）。

   这条区分最初被写错（把两者都说成「整幅透明」），由独立验收实测判 FAIL 后修正，
   并补了 `test_the_two_reasons_differ_in_what_the_bitmap_looks_like` 把它钉住。

## 门禁有效性（突变测试）

- 判据改回手写清单 `kind in {"invert"}` → **5 条测试红**。
- `LayerNode.bbox` 改回 `tuple(self.layer.bbox)` → parse 侧 1 条 + assets 侧 1 条红。

## 回归

`cd pyproject && uv run pytest -q` 的失败集合与基点**完全一致**（65 项，全部是既有红：
e2e/assets/fgui/parse 各处的 stream 与编辑器版本问题），无新增失败。

## 缺口

- 无法用真实 Photoshop 产出的 PSD 验证（本机无 PS）；fixture 是对已有图层打 adjustment
  tagged block 后重开，这是 psd-tools 能构造真实子类实例的唯一路径。
- `pixel_bbox` 的「空」判据比 psd-tools 的 viewport 回退略宽（它按面积判，库按是否恰为
  `(0,0,0,0)` 判），分歧只落在零宽/零高这类畸形矩形上，那条路径在 `rasterize` 处就已崩，
  未改（复审记为 P3 仅记录）。
- 降级节点每个会被整幅光栅化数次（colors / features / export 各一次，无缓存），
  成本随画布尺寸与降级层数增长；未改，记 P3。
- 按项目 GATES，本任务经历了 3 轮修复循环，超过 `MAX_FIX_ROUNDS=2`，故门禁为**降级交付**：
  最后一轮改动的 3 处由独立 agent 专项复验，而非完整四段门禁。
