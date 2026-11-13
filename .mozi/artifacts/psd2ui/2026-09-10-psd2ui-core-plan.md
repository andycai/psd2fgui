---
artifact_type: plan
feature_id: psd2ui-core
version: 3
status: derived
design: .mozi/work/artifacts/psd2ui/2026-09-10-psd2ui-core-design.md
design_version: 3
---

# 计划：PSD 解析内核与工程基线

## 任务单元序列

### T-01 建立 Python 包骨架与依赖

- **目标**：建立可安装的包与命令行入口，锁定依赖。
- **前置依赖**：无
- **范围**：`pyproject.toml`、`uv.lock`、`src/psd2ui/__init__.py`、`src/psd2ui/cli.py`、`src/psd2ui/commands/__init__.py`、`src/psd2ui/commands/parse.py`、`tests/__init__.py`
- **做法**：
  1. 写 `pyproject.toml`：`requires-python = ">=3.12"`，项目名 `psd2ui`，依赖 `psd-tools[composite]`，开发依赖 `pytest`；用 `[project.scripts]` 声明 `psd2ui = "psd2ui.cli:main"`。
  2. 写 `src/psd2ui/cli.py` 作为**命令框架**：用 `argparse` 构造顶层解析器，枚举 `src/psd2ui/commands/` 下的模块（排除 `__init__`），逐个导入并调用其 `register(subparsers)`；任一模块导入或注册抛错时，把模块名写入标准错误并以非 0 退出。框架自身不注册任何具体子命令。
  3. 写 `src/psd2ui/commands/parse.py`，提供 `register(subparsers)` 并注册子命令 `parse`，接受位置参数 `psd-path` 与 `--out`、`--variant`、`--force`；`main()` 返回 int 退出码。
  4. 运行 `uv sync` 生成 `uv.lock`。
- **完成定义 DoD**：`uv run psd2ui --help` 退出码为 0 且列出 `parse` 子命令；在 `commands/` 下放置一个导入即抛错的临时模块时，`uv run psd2ui --help` 以非 0 退出且标准错误含该模块名；`uv.lock` 存在且包含 `psd-tools` 及其合成扩展依赖。
- **验证**：`uv run psd2ui --help`；期望退出码 0 且输出含 `parse`。

### T-02 实现确定性序列化

- **目标**：提供 IR 与清单共用的确定性 JSON 写出能力。
- **前置依赖**：T-01
- **范围**：`src/psd2ui/ir/__init__.py`、`src/psd2ui/ir/serialize.py`
- **做法**：实现 `dump_json(obj, path)`：键名升序、缩进 2、`ensure_ascii=False`、末尾换行；实现浮点归一到 4 位小数后再序列化；禁止调用 `set` 或字典无序迭代结果直接入数组，提供 `stable_order(seq)` 供调用方显式排序。
- **完成定义 DoD**：对同一嵌套结构连续调用两次，产出文件字节相同；对含浮点尾差的输入（如 `0.1+0.2`）输出稳定为 `0.3`。
- **验证**：`uv run pytest tests/parse/test_serialize.py -q`；期望全部通过。

### T-03 实现图层树遍历与基础属性提取

- **目标**：产出 `01-parse/layers.json`。
- **前置依赖**：T-02
- **范围**：`src/psd2ui/parse/reader.py`、`src/psd2ui/parse/__init__.py`、`tests/parse/test_reader.py`
- **做法**：用 `psd_tools.PSDImage.open` 打开；递归遍历顶层与组；对每个图层取 `name`、`kind`、`bbox`、`visible`、`opacity`、`blend_mode`；按深度优先文档序分配 `n` + 6 位序号；记录 `parent` 与 `children`；画布信息取 `size`、`color_mode`、`depth`，`scale` 固定为 2。按契约 2 的 schema 输出。
- **完成定义 DoD**：对 `psd/demo.psd` 运行解析后，`01-parse/layers.json` 节点数为 50；背景层 bbox 为 `[0,0,750,1334]`；`Buttons` 组含 3 个子节点且父标识正确。
- **验证**：`uv run pytest tests/parse/test_reader.py -q`；期望断言节点计数、bbox 与父子关系全部通过。

### T-04 实现文字引擎数据提取

- **目标**：产出 `01-parse/text.json`，覆盖全部 16 个文字图层。
- **前置依赖**：T-03
- **范围**：`src/psd2ui/parse/text.py`、`tests/parse/test_text.py`
- **做法**：经 `layer.tagged_blocks.get_data(Tag.TYPE_TOOL_OBJECT_SETTING).text_data` 取 `RawData.value`；从 `EngineDict.StyleRun.RunArray[].StyleSheet.StyleSheetData` 读 `Font`、`FontSize`、`FillColor`、`Tracking`、`Leading`；字体名经 `ResourceDict.FontSet` 由 `Font` 索引解析；`FillColor` 为 0..1 归一化，乘 255 取整后转十六进制。按契约 3 输出。
- **完成定义 DoD**：`text.json` 含 16 个图层；`Shadow` 图层的字体为 `Impact`、字号为 66.67、填充色为 `#FFC087`；`ToggleLabel.label` 的字号为 58.33。
- **验证**：`uv run pytest tests/parse/test_text.py -q`；期望对上述三项的具体数值断言全部通过。

### T-05 实现图层样式提取

- **目标**：产出 `01-parse/effects.json`，覆盖全部 9 个带样式的图层。
- **前置依赖**：T-03
- **范围**：`src/psd2ui/parse/effects.py`、`tests/parse/test_effects.py`
- **做法**：遍历 `layer.effects`，按类型名映射到 `drop_shadow`、`inner_shadow`、`stroke`、`inner_glow`、`outer_glow`、`bevel_emboss`、`gradient_overlay`；读取 `angle`、`distance`、`size`、`color`、`opacity`；渐变叠加的色标从 `effect.descriptor[b'Grad'][b'Clrs']` 读取，每项取 `Clr`、`Lctn`、`Mdpn`，**全部色标写入数组**。按契约 4 输出。
- **完成定义 DoD**：`effects.json` 含 9 个图层；`Shadow` 层为 1 条 `drop_shadow` 且 `angle=90`、`distance=5`；`Outline` 层含 `drop_shadow` 与 `stroke` 两条；`Gradient.tmptxt` 的 `gradient_overlay` 色标数不少于 3。
- **验证**：`uv run pytest tests/parse/test_effects.py -q`；期望上述断言全部通过。

### T-06 实现像素取色与几何特征

- **目标**：产出 `01-parse/colors.json` 与 `01-parse/features.json`。
- **前置依赖**：T-03
- **范围**：`src/psd2ui/parse/pixels.py`、`tests/parse/test_pixels.py`
- **做法**：取 `layer.numpy()` 结果，**先乘 255 再转 uint8**（该方法返回值域为 0..1）；以 alpha 大于 0.8 的像素为掩码，对 RGB 取中位数得代表色，记录参与像素数；无足够不透明像素时该图层不入 `colors.json`。由 bbox 与像素计算 `aspect_ratio`、`fill_ratio`、`corner_radius`、`border_widths`、`row_col_constancy`；由图层树统计 `child_text_count`、`child_image_count`。按契约 5 输出。
- **完成定义 DoD**：`colors.json` 中背景层代表色为 `#398CBF`、装饰圆环为 `#00DE3F`、蓝色按钮为 `#00C8D5`；任一图层均未被误判为全透明。
- **验证**：`uv run pytest tests/parse/test_pixels.py -q`；期望三个具体色值与「无图层被误判透明」断言通过。

### T-07 实现字体探测与缺失留痕

- **目标**：解析字体来源并产出缺失清单。
- **前置依赖**：T-04
- **范围**：`src/psd2ui/parse/fonts.py`、`tests/parse/test_fonts.py`
- **做法**：按「工程字体资源目录 → 系统字体 → 回退映射」顺序解析；回退映射为 Myriad Pro → Helvetica Neue、Microsoft YaHei UI → PingFang SC；系统探测用 `psd_tools.psd_tools` 之外的字体枚举方式读取 `/System/Library/Fonts` 与 `/Library/Fonts`，或调用系统字体查询命令。命中的字体系返回真实字体名与来源；未命中的返回回退字体名、来源 `fallback` 与 `requested_font`。
- **完成定义 DoD**：对 `psd/demo.psd`，`Impact` 解析为来源 `system`；`Myriad Pro` 与 `Microsoft YaHei UI` 解析为来源 `fallback` 且缺失清单含这两项。
- **验证**：`uv run pytest tests/parse/test_fonts.py -q`；期望对存在与缺失两种情形分别断言通过。

### T-08 实现进阶特性降级与隐藏图层处理

- **目标**：对蒙版、剪贴蒙版、智能对象、调整层降级光栅化并留痕；隐藏图层跳过并留痕。
- **前置依赖**：T-03
- **范围**：`src/psd2ui/parse/degrade.py`、`tests/parse/test_degrade.py`
- **做法**：遍历时检测四类特性；命中时对该子树调用合成接口取得位图，写为 `pixel` 类型的降级节点，附 `degraded: {reason, source_kind}`；隐藏图层不进入可见节点，其名称记入 `skipped_hidden`。构造含人造蒙版与隐藏图层的 PSD 夹具用于测试。
- **完成定义 DoD**：对含隐藏图层的夹具，该图层不出现在可见节点中且进入 `skipped_hidden`；对干净样本，`degraded_nodes` 为空数组。
- **验证**：`uv run pytest tests/parse/test_degrade.py -q`；期望「隐藏跳过」「干净无降级」两类断言通过。

### T-09 实现清单与遥测写出

- **目标**：产出阶段报告、确定性 `manifest.json`（聚合）与遥测 `run.json`。
- **前置依赖**：T-03
- **范围**：`src/psd2ui/manifest.py`、`tests/parse/test_manifest.py`
- **做法**：实现 `write_stage(out_dir, stage, payload)` 写 `<NN-stage>/stage.json`；实现 `aggregate(out_dir)` 扫描全部 `stage.json`，按路径排序合并产物清单、按固定顺序排列阶段状态，合成唯一的 `manifest.json`。`manifest.json` 写 `input`（相对路径 + `sha256`）、`tool`（名称 + 版本）、`stages`、`artifacts`（每个产物的相对路径 + 内容哈希）、`missing_fonts`、`degraded_nodes`、`skipped_hidden`；**不写**时间戳、绝对路径、run 标识与耗时。`run.json` 写 `run_id`、`started_at`、`stage_durations`。
- **完成定义 DoD**：`manifest.json` 中不出现任何绝对路径或时间戳；`run.json` 中存在 `stage_durations`；以不同的 `stage.json` 写入顺序调用 `aggregate` 两次，`manifest.json` 字节相同。
- **验证**：`uv run pytest tests/parse/test_manifest.py -q`；期望对「无绝对路径」「无时间戳字段」的断言通过。

### T-10 实现 IR 级变体夹具

- **目标**：提供四类变换，且不回写 PSD。
- **前置依赖**：T-03
- **范围**：`src/psd2ui/variants.py`、`tests/variants/`
- **做法**：实现 `scramble_names`（确定性映射，同一输入产出同一映射）、`hide_layers`、`inject_duplicates`、`swap_fonts`；变换作用于已解析的 IR 对象并重新写出产物；解析入口接受 `--variant` 并在加载 PSD 后、写出前应用。
- **完成定义 DoD**：施加 `scramble-names` 后产物中无原始图层名残留，且同一输入两次运行映射一致；运行前后 `psd/demo.psd` 的 `sha256` 不变。
- **验证**：`uv run pytest tests/variants -q`；期望「名称已替换」「映射稳定」「PSD 哈希不变」断言通过。

### T-11 端到端接线与确定性验证脚本

- **目标**：串联解析各阶段并按契约 1 落盘，提供重复运行比对。
- **前置依赖**：T-03 至 T-10
- **范围**：`src/psd2ui/commands/parse.py`、`src/psd2ui/parse/pipeline.py`、`scripts/check_determinism.py`、`tests/parse/test_layout.py`、`tests/parse/test_determinism.py`
- **做法**：在 `parse` 子命令中依次调用读取、文字、样式、像素、字体、降级，产物落到 `<out>/01-parse/`；结束时调用 `write_stage` 写 `<out>/01-parse/stage.json` 并调用 `aggregate` 合成 `<out>/manifest.json`，遥测落到 `<out>/run.json`；`check_determinism.py` 接受输出目录，`--quick` 模式比对 `01-parse/` 全部文件与 `manifest.json` 的哈希。
- **完成定义 DoD**：`uv run psd2ui parse psd/demo.psd --out artifacts/demo` 退出码 0，`01-parse/` 下五类文件齐备；连续两次运行后 `check_determinism.py` 报告一致。
- **验证**：`uv run psd2ui parse psd/demo.psd --out artifacts/demo` 后执行 `python3 scripts/check_determinism.py artifacts/demo --quick`；期望退出码 0 且输出「一致」。

### T-12 交付命令框架与聚合函数的稳定性

- **目标**：确认 D-6 的公共设施可被下游六个切片直接使用。
- **前置依赖**：T-01、T-09
- **范围**：`src/psd2ui/cli.py`、`src/psd2ui/commands/__init__.py`、`src/psd2ui/manifest.py`、`tests/parse/test_cli_framework.py`
- **做法**：编写测试覆盖三条下游会依赖的契约——命令框架能发现并注册多个模块；模块加载失败时以非 0 退出并指出模块名；`aggregate` 在只有部分 `stage.json` 存在时仍产出合法 `manifest.json`。
- **完成定义 DoD**：三条契约各有一条通过的测试；下游切片的 `commands/<slice>.py` 只需实现 `register(subparsers)` 即可被 `uv run psd2ui <slice> --help` 列出。
- **验证**：`uv run pytest tests/parse/test_cli_framework.py -q`；期望全部通过。

### T-13 补充工作副本忽略规则

- **目标**：让工作副本目录不依赖本机全局配置即被忽略。
- **前置依赖**：无
- **范围**：`.gitignore`
- **做法**：在既有 `.gitignore` 中追加一节，显式忽略仓库根下的 `.tmp/`，并写明理由为「不得依赖本机全局忽略配置」。不改动既有任何规则。
- **完成定义 DoD**：`git check-ignore -v .tmp/demo/index.html` 输出指向仓库内 `.gitignore` 而非全局配置。
- **验证**：`git check-ignore -v .tmp/demo/index.html`；期望输出路径含仓库根 `.gitignore`。
