# 任务简报：PSD 输入规范文档

## 目标

给 psd2ui 写一份 PSD 输入规范文档：harness 用它检查输入源 PSD 是否合规；旧项目 PSD 改造的参考；图层命名规范的唯一权威。范围确认：markers 体系为唯一权威、v1 后缀标 legacy；只写文档，不新增检查代码。

## 判据

- c1: 文档为中文、落地 `docs/psd-spec.md`，硬性要求与标记规则每条附「检查方法」（psd-tools 可判定字段或可执行命令），harness 可按文档逐条核对输入 PSD。
- c2: 词表与代码闭集机械对拍一致：第 3.2 节标记词表 = `MARKER_CODES` 键集合；第 5 节后缀词表 = `component_rules.json` 全部家族后缀；第 7.2/7.3 节诊断码 = `ERROR_CODES` / `WARNING_CODES`。
- c3: 文档声明 markers 为唯一权威、suffix 为 legacy，含 v1 后缀到新规范的映射表与旧 PSD 改造步骤（每步附验证方式）。
- c4: 文档给出的命令在仓库根实跑通过：`uv run --project pyproject psd2ui uiir psd/demo.psd --check` 退出码 0；第 9 节对拍命令可运行且输出集合与文档词表一致。

## 这次不做的事

- 不写配套检查脚本（用户选定只写文档）。
- 不修改任何源码、词表或诊断码。
- 不处理 `Tools/` 下 v1 规范文档本身（只被引用与取代声明）。
