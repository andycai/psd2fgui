# psd2fgui

把一个 PSD 设计稿转换为 **FairyGUI 工程**。组件类型由解析结果自动判定，不依赖 PSD 中的
图层命名；内容完全相同的图片会被合并为同一份资源，不会导出多份冗余图片。

这是 [`psd2ui`](../psd2ui) 的 FairyGUI 分支：目录形状与它一致，但 HTML 与 Unity UGUI 两条
管道连同对应命令、模板、测试与脚本都已删除。两个仓库互相独立——各自 `uv sync`、各自跑
测试，任何一边都不 import 另一边。

多份 PSD 可以共用一个组件库：界面里复制的组件按内容哈希回到库里的定义，产物里写成
跨包引用而不是副本；一次也能构建整批文档，共用一个 FairyGUI 工程。

## 文档

| 文档 | 管什么 |
| --- | --- |
| 本文 | 首页：这是什么、三条命令、产物落在哪、去哪查细节 |
| [`USAGE.md`](USAGE.md) | **使用权威**：每个子命令的参数、退出码、产物字段、验收与检查脚本 |
| [`docs/psd-spec.md`](docs/psd-spec.md) | **输入权威**：图层标记词表、结构要求、诊断码表（被测试解析，见下） |

两份权威不互相复制：本文不给参数取值，`psd-spec.md` 不讲怎么敲命令。`psd-spec.md` 的
码表被 `pyproject/tests/uiir/test_diagnostic_codes.py` 与
`scripts/tests/test_check_psd_structure.py` 与代码对拍，所以它不能被合并进 `USAGE.md`。

## 快速开始

只依赖 Python 3.12+ 与 [uv](https://docs.astral.sh/uv/)；FairyGUI Editor 与 PhotoCraft 只在
特定步骤需要，完整清单与安装见 [`USAGE.md`](USAGE.md#环境要求与安装)。

```bash
uv sync --project pyproject                              # 创建 pyproject/.venv 并安装依赖
uv run --project pyproject python scripts/check_env.py   # 体检：缺什么工具就打印修复命令

uv run --project pyproject psd2ui build --src art/screens/ugui-demo.psd          # 唯一目标
uv run --project pyproject psd2ui batch art/screens/ugui-demo.psd --out artifacts/batch  # 多份文档
uv run --project pyproject psd2ui library art/library               # 组件库索引
```

`build` 按节点组合管道（`parse` → `classify` → `assets` → `ir` → `fgui`，`ir` 按引擎条件进入），
任一节点失败立即中止并以非 0 退出、指名失败的节点与其产物目录。每条命令的参数与判定规则
见 `USAGE.md`。

产物按约定落位，不需要参数：

| 产物 | 位置 |
| --- | --- |
| 中间产物 | `artifacts/<文档名>/` |
| FairyGUI 工程 | `fguiproject/` |

## 界面入口

一次生成后，产物里有一个「打开即见完整界面」的入口：

| 端 | 入口 | 打开方式 |
|---|---|---|
| FairyGUI | `fguiproject/assets/ugui-demo/ugui-demo.xml` | 用 FairyGUI Editor 打开 `fguiproject/game.fairy` 工程，进入 `ugui-demo` 组件 |

`artifacts/ugui-demo/manifest.json` 的 `entries` 是**程序读取入口的权威字段**：

```json
{
  "entries": {
    "fgui": {"kind": "component", "path": "fguiproject/assets/ugui-demo/ugui-demo.xml"}
  }
}
```

入口路径逐字符出现在 `outputs` 清单里，因此两者可以互相印证；没有可用入口时，写清单的
过程直接报错，不会填入空串或伪造路径。

## 验收

```bash
uv run --project pyproject pytest pyproject/tests/e2e pyproject/tests/acceptance -q
```

`build` 的规范运行还会写 `artifacts/ugui-demo/acceptance.json`（五项，其 `fgui-open` 需人工
确认）；确定性重放、整屏真值、两个 FGUI 引擎对比等检查，以及每条命令的全部参数与产物字段，
见 [`USAGE.md`](USAGE.md#验收与回归检查)。
