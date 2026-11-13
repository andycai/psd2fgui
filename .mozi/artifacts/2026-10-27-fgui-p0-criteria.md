# FGUI 零命名链路 P0 验收判据

来源：`Tools/PSD转FairyGUI生产方案_v2.md` §10.1 的 P0 五个切片。
范围：`pyproject/src/psd2ui/uiir/`、`pyproject/src/psd2ui/commands/uiir.py`、
`pyproject/tests/uiir/`、`pyproject/src/psd2ui/parse/text.py` 的提取函数拆分。

## 判据

- c1：语料能枚举出预期界面数、SO 数与链接数；每个错误场景各有独立 fixture 且真失败（`--check`/构建返回错误码）。
- c2：`layer_id` 命中率与 `-1` 检测、SO 的 `kind`/`unique_id`/内部字节 hash、画板识别、文本与形状保持逐项有断言；整篇缺 `lyid` 走 `LAYER_ID_FALLBACK`，部分缺失走 `LAYER_ID_MISSING`；新增字段进新 schema，`01-parse` 既有产物不变。
- c3：插入或隐藏图层后 uid 不漂移；改名后 uid 不变；同一 `unique_id` 双定义只有一个 owner 或报 `SO_OWNER_CONFLICT`；改 PSD 文件名按内容 hash 迁移并写入 `renames`。
- c4：`--check` 对 fixture 输出预期错误集；包依赖图无环、无越界；`psd/demo.psd` 仍判为 1 个界面 1 个包。
- c5：同一 fixture 两次运行产物逐字节相同；无 Photoshop 时报告 `RENDER_FALLBACK` 并列出丢失样式；基线 A 能指名超差图层；基线 B 能出逐层漂移排名。
