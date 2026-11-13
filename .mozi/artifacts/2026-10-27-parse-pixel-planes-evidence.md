# bug-fix 交付证据：像素平面被假设成固定四通道

候选：`992653d`
基点：`85074e8`
修复提交：`eceedf2`（解析边界）、`b347837`（导出边界）、`992653d`（文档）

## 两个报告的缺陷

| 形态 | 旧行为 | 新行为 |
| --- | --- | --- |
| 白底文档的底层（Photoshop Background，无透明通道） | `IndexError: index 3 is out of bounds for axis 2 with size 3` | 不透明 `#FFFFFF`、alpha 255，正确导出 |
| 透明画布上的空像素层（无通道数据） | `TypeError: unsupported operand type(s) for *: 'NoneType' and 'float'` | 全透明位图、`fill_ratio=0.0`、无颜色记录，不中止整篇 |

两条都经真实 CLI 复现（`exit=1`）与修复后复验（`parse`/`assets` 均 `exit=0`）。

## 根因

`parse/pixels.py` 与 `assets/export.py` 各存一份**完全相同**的转换，都假设 `numpy()` 返回
固定四通道、且永不为 `None`。实际语义由 psd-tools 决定（`numpy_io.py:247-302`，实测确认）：

- 只在图层带透明平面时才拼上该平面 → RGB 文档的无透明通道层只有 3 个平面；
- 没有任何通道存数据时返回 `None`。

「无透明通道 = 不透明」符合 PSD 语义：Photoshop 对 Background 层**不写**透明通道，
因为该层按定义就是不透明的（`composite.py:502-514` 的 `_is_background_layer` 以
「无 TRANSPARENCY_MASK」定义 Background）。

## 修复过程中暴露的连带缺陷

1. **同类第三形态**：灰度文档是 1 或 2 个平面，同样崩（实测 `IndexError ... size 2`）。
   已一并展开为 RGB。
2. **CMYK 不是「多一个通道」而是「换一套含义」**：CMYK 无透明通道时同样是 4 个平面，
   与 RGBA 形状完全相同，按 RGBA 读会把 K 当 alpha。基线实测**静默错色**
   （导出 `[255,255,0,0]`，psd-tools composite 真值 `[0,0,255,255]`，`exit 0`）。
   现在按文档色彩模式判定，未建模模式**按名拒绝**，报错含 node id、图层名与文档模式。
3. **崩溃只是后移**（复审 R1，P1，实测确认）：只修解析后，空层 + 0×0 矩形会交出
   零面积位图，`03-assets` 在 `nineslice.detect` 的零长轴归约处抛
   `zero-size array to reduction operation minimum which has no identity`，报错不指认图层。
   修复：零面积位图不可能成为资源（没有可写内容，也没有编码器肯写），两处入口都不再作为
   source；`nineslice.detect` 以既有的 `degenerate_band` 原因拒绝而非抛错。
4. **零面积框的数值口径**：`fill_ratio` 原本会除零。现在与 `aspect_ratio`、
   `row/column_constancy` 一致地回答 `None`——「没东西可测」与「测出来是 0」在 `classify`
   里不等价（`None` 永不匹配规则，`0.0` 可以满足比较）。
5. **去掉 `LayerNode.color_mode` 的 `"RGB"` 默认值**：漏填就会把非 RGB 文档静默当 RGB，
   正是该字段要防的那个错误。现在漏填即 `TypeError`（实测）。
6. **两处重复实现合并**：`assets.layer_rgba` 委托 `parse.pixels.layer_rgba`，否则两个阶段
   会再次各自漂移。

## 门禁有效性（突变测试）

- 去掉 `None` 守卫 → 空层用例红（`TypeError`）。
- 去掉 3 平面展开 → `node n000000 ('Background') has 3 pixel planes...`。
- 去掉 `_carries_pixels` 面积守卫 → 端到端用例红。
- 去掉 `nineslice` 零面积守卫 → `ValueError: zero-size array to reduction operation`。
- 三条独立验收方自建 fixture 同样对上述三处修复敏感（B 段 r17）。

## 独立验收 B（17/17 PASS）

由独立只读 agent 在 `git archive 85074e8` 导出的基点源码上做「修复前」对照，再在候选上复验：

- 旧行为对照：白底 `IndexError`、空层 `TypeError`、灰度 `IndexError`、CMYK 静默错色，全部复现；
- 新行为：白底 `#FFFFFF`/alpha 255、空层全透明且无颜色记录、灰度 1/2 平面均正确展开；
- 零面积：`parse` 与 `assets` 均 `exit 0`，0×0 节点不入 `slice.json` 的 usages，
  同文档的正常图层照常导出（未把整篇跳空）；
- `nineslice.detect` 对 (0,0,4)/(0,5,4)/(5,0,4) 均返回 `degenerate_band`；
- `LayerNode` 省略 `color_mode` 确实 `TypeError`，`reader.py:131` 确实传值；
- CMYK 报错含 node id / 图层名 / 文档模式三项，定位充分；
- 回归：候选与基点失败数同为 65，失败集合逐条一致（`tests/parse`+`tests/assets` 各 27 条，`diff` 为空）；
- `check_determinism.py` → 7 文件逐字节一致；`-W error::RuntimeWarning` 下 6 个 fixture 全部干净。

## 独立复审 C（8 条 finding）

| id | 严重度 | 处置 |
| --- | --- | --- |
| R1 零面积位图拖垮 03-assets | P1 | **已修**（复审自己标「推断」，父级实测定罪） |
| R2 非零 bbox 的空层被导出成透明资源 | P2 | **讨论**：实测该形态能走完整条 `build`（三段产物齐全），不会崩；是否算「真实资源」是产品口径，需你定 |
| R3 CMYK 由静默错色变为拒绝解析 | P2 | **已改**：拒绝保留（静默错色更糟），报错改为可定位并点明文档级属性 |
| R4 fixture 依赖 `mask_data` 被抹掉的接缝无断言 | P2 | **已修**：三处 fixture 加 `assert node.degraded is None` |
| R5 `_constancy` 的 `None` 分支无断言 | P2 | **已修**：补 `row/column_constancy is None` 断言 |
| R6 `fill_ratio` 0.0 与 constancy None 口径不一 | P3 | **已修**：统一为 `None` |
| R7 `color_mode` 默认 `"RGB"` 留了静默入口 | P3 | **已修**：改为必填 |
| R8 两个旧用例自复刻了 `numpy()*255` 假设 | P3 | **仅记录**：改用它反而失去独立判据（自证），且 `demo.psd` 每层都带透明通道，不暴露问题 |

## 需要你知道的一处破坏性变更

**CMYK 文档现在会被拒绝解析，而基线是「能跑但导出错色」。** 我选择拒绝：导出
`[255,255,0,0]` 这种静默错色会一路流到三端产物里，比明确失败更难发现。但如果你有 CMYK
文档需要跑通，这是一处行为变更——需要的是把 CMYK → RGB 的转换补上（psd-tools 的
`composite()` 已能做，是取色路径要改），而不是回退成静默错色。

## 缺口

- **无真实 Photoshop 产出的语料**：白底/空层/灰度/CMYK 四种 fixture 都是用 psd-tools
  构造或改造真实图层（清空通道、抹掉记录矩形），不是 PS 亲手写的文件。
- **CMYK 只验到「拒绝」，没验「转换正确」**：转换路径未实现。
- **非零 bbox 的空层仍会导出透明资源**（R2，仅讨论未改），下游会把这张图当 Image 组件。
- 项目门禁 `scripts/check.py` 不含 pyright/ruff，故 `export.py` 里 3 条既有类型错误
  （`Counter.subtract` 的泛型推断）与 markdown 的 `MD060` 未处理——它们都在基点就存在。
- 全量测试有 1 条**偶发**：`tests/uiir/test_render.py` 在并行工作流正在改写该文件时
  出现过一次失败，复跑即恢复（单跑 `tests/uiir` 140 项全通过）。与本任务改动无关。
