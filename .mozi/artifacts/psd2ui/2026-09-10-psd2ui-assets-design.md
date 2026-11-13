---
artifact_type: design
feature_id: psd2ui-assets
version: 3
status: approved
approved_at: 2026-09-10T17:26:34+08:00
frd: .mozi/work/artifacts/psd2ui/2026-09-10-psd2ui-assets-frd.md
frd_version: 2
depends_on: [psd2ui-core]
allowed_paths:
  - src/psd2ui/assets/
  - src/psd2ui/commands/assets.py
  - tests/assets/
  - artifacts/demo/03-assets/
verification:
  - uv run pytest tests/assets -q
  - uv run psd2ui assets --out artifacts/demo
  - uv run psd2ui assets --out artifacts/demo --enable-phash
---

# 设计：图片资源导出、去重与九宫格

## 上游引用

- 关联 FRD：`.mozi/work/artifacts/psd2ui/2026-09-10-psd2ui-assets-frd.md`（版本 1，已批准）
- 切片标识：`psd2ui-assets`
- 前置依赖：`psd2ui-core`

## 架构决策

### D-1 资源身份由「内容 + 九宫格结构」共同决定

FRD 的 AC-4 要求把 20×20 的滚动条底图与同资源的 20×200 拉伸实例判为同一资源：二者四角与四边内容逐字节相同，但**尺寸不同**，等尺寸的精确像素比对无法合并它们。因此资源身份定义为三元组：

```
资源身份 = (九宫格归一化指纹, 拉伸模式)
```

九宫格归一化指纹的构造：对图像检测四边可拉伸带（行列像素恒定区间），把图像划分为九宫格；**只对四角区域与四边区域的内容采样**，同时记录 border 宽度比例，忽略中间可拉伸区。同源的两张图因角与边内容一致、仅中心区被拉伸，指纹相同。

**不得引入「形状相似度 + 颜色容差」这类拟合阈值**。样本实测给出了反例：同名的 `ref VbarBG.vbarbg` 有两个实例——20×200 与 30×341。前者与 20×20 主图四角逐字节相同（maxΔ=0），是真正的同源实例；后者角区为深灰 `(25,25,25)`、border 10，颜色与主图的黑色 `(0,0,0)`、border 5 均不同，**并非同源**。若为凑合 30×341 与主图而放宽到形状相似度阈值，则该阈值同时会把 30×341 的灰色滚动条底图与 450×341 的绿色面板 `Panel.bg` 并为同一资源（二者角几何同族、仅颜色不同），产出把绿色面板与灰色滚动条合并成一份 PNG 的错误产物。因此合并判据只允许是**结构等价**（角区与边区内容一致），不允许是**相似度拟合**。

被否决的替代做法：纯像素完全一致比对（FRD 明确的 B 方案保底分支）。它是保底而非主路径——对样例会漏掉 AC-4 这一确凿用例。实际实现中二者并存：先做像素级精确匹配（零误判、成本低），未命中者再进入九宫格归一化匹配。

### D-2 九宫格检测：以「恒定带」为依据，并强制置信度门槛

检测算法：分别扫描四边的行与列，判定像素值在整条线上是否恒定（含容差）。恒定带的宽度即候选 border。额外要求：

- border 每边不超过该方向尺寸的一半（AC-5）。
- 四角区域必须非恒定（否则整图可拉伸，说明这不是九宫格资源）。
- 中间区必须显著大于 1 像素，否则退化为贴图。

任一条件不满足即判为不可拉伸，不输出 border（AC-6）。

被否决的替代做法：按固定比例猜测 border（如各取 1/3）。落选原因是必然在部分资源上输出错误 border，导致三端拉伸变形。

### D-3 拉伸感知合并必须与分类模式解耦

合并逻辑只读 IR 的几何与像素数据，**不读图层名**。标注模式下的 `ref ` 前缀与 `.sliced` 后缀仅作为可选的佐证信号写入证据字段，可作为 tie-break，但不构成合并的必要条件——否则自动模式（名称被打乱）将无法合并，AC-4 在黄金判据下失败。

被否决的替代做法：以 `ref ` 前缀为主判据。落选原因是该信号在自动模式下完全消失。

### D-4 使用点与源图分离记录

一个资源可能被多处使用且目标尺寸各异。因此 `03-assets` 下区分两个概念：

- **源图**：每个资源身份恰好一个 PNG，尺寸为原始内容尺寸。
- **使用点**：每个引用该资源的节点各一条记录，含目标 bbox、源图路径、border 与拉伸模式。

这样三端生成器既能只打包一份源图，又能按各自目标尺寸正确还原。

## 接口 / 数据 / 行为契约

### 契约 1：CLI

```
psd2ui assets --out <output-dir> [--enable-phash] [--phash-threshold 0.98]
```

- 默认关闭感知哈希；开启时附加相似度匹配。
- 输出目录 `03-assets/` 覆盖式写入。

### 契约 2：资源记录（`03-assets/slice.json`）

```json
{
  "schema": "psd2ui.slice/1",
  "resources": {
    "r000001": {
      "file": "psd2ui-assets/r000001.png",
      "size": [20, 20],
      "border": [4, 6, 4, 6],
      "stretchable": true,
      "confidence": 0.91
    }
  },
  "usages": [
    { "node": "n000021", "resource": "r000001", "target_bbox": [570, 394, 600, 735],
      "stretch_mode": "nine_slice" },
    { "node": "n000055", "resource": "r000001", "target_bbox": [580, 892, 600, 1092],
      "stretch_mode": "nine_slice" }
  ]
}
```

- `border` 顺序为 `[left, bottom, right, top]`，与 Unity 精灵边框顺序一致，避免三端各自换算。
- `stretchable` 为 false 时 `border` 为 `null`。
- 文件名以资源标识命名，保证确定性且与导出顺序无关。

### 契约 3：去重记录（`03-assets/dedup.json`）

```json
{
  "schema": "psd2ui.dedup/1",
  "groups": [
    { "resource": "r000001",
      "members": ["n000021", "n000055"],
      "basis": "nine_slice_fingerprint",
      "evidence": { "corner_hash": "9f2c...", "border_ratio": [0.2, 0.0058, 0.2, 0.0058] } }
  ],
  "stats": { "nodes_considered": 22, "resources_exported": 7, "merged": 3 }
}
```

- `basis` 取值：`pixel_identical`、`nine_slice_fingerprint`、`phash`。
- 每个分组必须给出可读证据，满足 AC-3 的可审计要求。

### 契约 4：确定性

- PNG 导出使用固定压缩参数，不含时间戳或文本元数据块。
- 资源标识按确定性遍历分配。
- `dedup.json` 与 `slice.json` 的分组与使用点按节点序排列。

## 文件地图

| 路径 | 职责 |
|---|---|
| `src/psd2ui/assets/export.py` | 图层到 PNG 的导出（固定参数） |
| `src/psd2ui/assets/dedup.py` | 像素级与九宫格归一化去重 |
| `src/psd2ui/assets/nineslice.py` | 恒定带检测、border 判定与置信度 |
| `src/psd2ui/assets/phash.py` | 可选感知哈希 |
| `src/psd2ui/assets/record.py` | `slice.json`/`dedup.json` 写出 |
| `src/psd2ui/commands/assets.py` | `assets` 子命令的注册与实现 |
| `tests/assets/` | 检测、去重、回退与确定性测试 |
| `artifacts/demo/03-assets/` | 资源产物落盘位置 |

## 执行边界

- 只读消费 `01-parse` 产物；不得修改 `parse/`、`ir/`、`classify/`，不得触碰三端产物目录。
- `depends_on: [psd2ui-core]`；与 `psd2ui-classify` 可并行。
- **遵循 core 的 D-6**：本切片只新增自己的命令模块，不修改 `src/psd2ui/cli.py`；只写自己的阶段报告 `artifacts/demo/<NN-stage>/stage.json`，不写 `artifacts/demo/manifest.json`，该文件由 `manifest.aggregate()` 统一合成。

## 需求与验收映射

| 需求 | 契约 | 主要路径 | 验证 |
|---|---|---|---|
| REQ-1 | 契约 2 | `assets/export.py` | `pytest tests/assets/test_export.py`；AC-1 |
| REQ-2 | 契约 3 | `assets/dedup.py` | `pytest tests/assets/test_dedup_pixel.py`；AC-2、AC-3 |
| REQ-3 | 契约 3 | `assets/phash.py` | `pytest tests/assets/test_phash.py` |
| REQ-4 | D-2 | `assets/nineslice.py` | `pytest tests/assets/test_nineslice.py`；AC-5 |
| REQ-5 | D-1、D-3 | `assets/dedup.py` | `pytest tests/assets/test_dedup_nineslice.py`；AC-4 |
| REQ-6 | D-2 | `assets/nineslice.py` | `pytest tests/assets/test_fallback.py`；AC-6 |
| REQ-7 | 契约 2、3 | `assets/record.py` | `pytest tests/assets/test_record.py`；AC-7 |
| REQ-8 | 契约 4 | 全部 | `pytest tests/assets/test_determinism.py`；AC-8 |

## 回归风险

| 风险 | 影响 | 观察方式 |
|---|---|---|
| 九宫格指纹对噪声敏感 | 同源资源未被合并（AC-4） | `test_dedup_nineslice.py` 直接使用样本中的真实同源对（20×20 与 20×200）断言合并 |
| 为提高召回而放宽为相似度阈值 | 不同色资源被错误合并，产出错误 PNG（AC-4 反例） | `test_dedup_nineslice.py` 断言 30×341 实例与 450×341 面板**不得**与 20×20 主图合并，并把两者的实测颜色与 border 固化为可执行证据 |
| 恒定带误检 | 输出错误 border 致拉伸变形（AC-6） | `test_fallback.py` 构造渐变边缘与非恒定边样本，断言不出 border |
| PNG 元数据引入非确定性 | 重复运行字节不一致（AC-8） | `test_determinism.py` 双次导出比对文件哈希 |
| 感知哈希误判合并 | 不同资源被合并且无痕迹 | 默认关闭；开启时要求 `basis` 显式记录为 `phash` 并可审计 |
| 使用点与源图尺寸不一致 | 三端还原时拉伸错位 | `test_record.py` 断言每个使用点的目标 bbox 与资源尺寸关系自洽 |
