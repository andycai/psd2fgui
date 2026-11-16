# 墨子 (Mozi) — 项目架构与稳定事实

> 本文件由目标项目拥有：`copy` 只写一次，之后归你改。记录源码无法推导的稳定事实。

## 写什么

一行一条 `- **主题：** 内容`，一条只讲一个事实：模块与包的所有权、依赖方向、不允许出现的边；长期不变的约束（协议语义、持久化格式、安全不变式、部署拓扑）；只有长期维护者才知道的「为什么长这样」。引用代码写符号名不写行号（行号会漂移）；引用数字带时间锚（`截至 2026-10`），否则改写成取数命令。

## 不写什么

源码、测试或 `git log` 能直接读出的调用链与函数签名；会随时间漂移的计数、耗时与文件清单；待办与方案权衡（归 Agent Note）；沟通人格与偏好（归 [`USER.md`](USER.md)）、工具怪癖（归 [`MEMORY.md`](MEMORY.md)）。

## 验证入口

> 填具体命令与判定标准，不写结果与耗时。

- **构建：** `uv sync --project pyproject`。失败即不可交付。
- **测试：** `uv run --project pyproject pytest -q`（在仓库根执行，收集全部用例）。全绿才算验证过。
- **实跑：** `uv run --project pyproject psd2ui build --src art/screens/ugui-demo.psd`；中间产物写到 `artifacts/ugui-demo/`，产物写到 `fguiproject/`。行为类 `实测` 以它为准；进不去时降级为 `推断`，附日志或检查输出。
- **知识层：** 没有自检脚本（上游 v6 删了 `docs/mozi/scripts/check.py`）；漂移用 `python3 ~/Workspace/github/andycai/moziv2/mozi.py status -t .` 判，退出 1 即漂移；内容规则按 `docs/mozi/AGENTS.md` 自检那四条人工核。
## 稳定事实

- **仓库布局：** Python 工程整体在 `pyproject/`（`pyproject.toml`、`uv.lock`、`src/psd2ui/`、测试与脚本目录、不入库的 `.venv`、`pyrightconfig.json`）；输入 PSD 按用途分两处——界面进 `art/screens/`、组件库 kit 进 `art/library/`（`psd2ui library` 的默认目录）——产物 `artifacts/`、`fguiproject/` 留在仓库根。包内 `REPO_ROOT` 从 `pyproject/src/psd2ui` 回推仓库根，产物路径相对命令运行目录。
- **只出一端，与 psd2ui 独立：** 本仓库是 `psd2ui` 的 FairyGUI 分支：同一套目录形状（`pyproject/`、`art/`、`artifacts/`、`fguiproject/`、`ofgui/`、`docs/`、`skills/`），但 HTML 与 UGUI 两条管道连同它们的节点、命令、模板、测试、脚本都已删除，`ALL_TARGETS` 只剩 `fgui`。两个仓库各自 `uv sync`、各自跑测试，**不允许互相 import 或共享 venv/路径**：本仓库的任何文件都不得指向 `../psd2ui`。上游 psd2ui 的改动不会自动到这里，需要移植时按切片搬并各自跑测试。
- **节点与目标：** 管线由节点组成（`parse`、`classify`、`assets`、`ir`、`fgui`），目标决定节点子集：`fgui` = parse+classify+assets+ir+fgui。`pipeline.resolve` 取所选目标节点的并集、按 `ORDER` 排序，共享节点只跑一次；节点声明 `requires` 与可选 `gate`，`ir` 的 gate 只在 FGUI 的 IR 引擎（或 `auto` 遇上路径承诺了包的文档）时打开。任一节点失败立即中止，以非零退出码指出节点与其产物目录；被 gate 掉的节点记为 `skipped`，从不记为 `ok`。命令注册由 `cli.py` 发现 `commands/` 下的模块完成，框架自身不注册任何子命令。
- **产物目录按约定，不靠参数：** 中间产物 `artifacts/<文档名>/`，FairyGUI 工程 `fguiproject/`。`ir` 节点没有编号目录，它在输出根写 `uiir.json`/`diagnostics.json`；其余节点各写 `<NN>-<节点>/stage.json`。聚合清单与入口清单只描述本目录实际产出的目标（由 stage report 判定），缺席的目标不会让运行失败。
- **产物与遥测分离：** `manifest.json` 必须逐字节确定（输入哈希、阶段状态、产物清单与哈希），`run.json` 允许逐次变化（run 标识、开始时间、耗时）。新增字段先判定它属于哪一份，不存在「部分排除」的例外清单。
- **归一化写出：** 全部 JSON 经 `ir/serialize.py` 写出——键名排序、缩进 2、`ensure_ascii=False`、末尾换行、浮点归一到固定小数位。这是确定性契约的唯一实现点。
- **包由路径给出，不由图层名给出：** 规则只有一处实现：`uiir/roles.role_of(path)` —— `art/screens/**/<名>.psd` 是界面包 `<名>`，`art/library/<名>/` 下的每份 PSD/PSB 合起来是库包 `<名>`，`art/library/<名>.psd` 是库包 `<名>`；其余路径报 `PACKAGE_PATH`（错误），确认不了就不猜。一个 PSD 一个包：整张画布就是那个包的全部内容，界面包在包根生成 `Screen`。库组件是**库文档的顶层组或智能对象**，组件 id 取图层名剥标记后的 base；库容器规则（顶层唯一一个子层全是组的组 = 透明容器）也只有一处实现：`library.container_children`。`#screen`/`#lib`/`#comp` 不再声明任何东西（前两个仍被剔除以保持旧文件的显示名与文件名稳定，后一个已取消并报 `UNKNOWN_MARKER`）。三个读者必须同规：结构检查器 `structure.check_tree`、导出器 `uiir/build._scope_children`、库索引 `library.document_root`——后两者共用 `container_children`，包身份则共用 `roles.role_of`。改这条规则须同上修改并跑 `tests/uiir`、`tests/test_library.py`、`scripts/tests`。
- **fgui 阶段按路径选引擎：** `psd2ui build` 的 fgui 阶段默认 `--engine auto`：路径承诺了包的文档（`screens/` 或 `library/` 下）交给 IR，一个文档一个包；其余路径走 legacy 生成器（一文件一包）。分工的理由是可验证的而非风格：IR 引擎对无包路径的文档会丢掉 legacy 分类出的组件（`art/screens/ugui-demo.psd` 实测 12 个），legacy 引擎则不读路径约定（同一份文档实测只出一个以文件名命名的包）。两边都不得自行实现对方的规则。
- **解析与分类分离：** `parse/` 只描述「有什么」（图层树、bbox、样式参数、像素特征），组件类型判定只在 `classify/`；三个生成器只消费分类产出的单根组件树，对分类模式无感知，也不回读解析产物补信息。
- **清单聚合唯一写者：** 各阶段只写自己的 `<out>/<NN-stage>/stage.json`；聚合清单只由 `manifest.aggregate()` 写，产物哈希从磁盘重算而非信任阶段报告。
- **组形态组件的桥是结构指纹：** SO 副本丢 uuid、保 payload；组副本丢 `lyid`（uid 源于它）、保子层结构，所以组不改 uid，而是在选 key 处重定向。索引的 `content_hash` 一张表两种形态共用。组件形态决定产物形态：组组件才有 controller/`gearDisplay`/槽位，SO 组件只有一张放置栅格——因此**组件必须是组，SO 只承载像素**。
- **跨 PSD 复用靠 payload 哈希：** 从 kit 复制的组件拿到新 `unique_id`（Photoshop 行为，实测），uuid 不能跨文档桥接；副本 payload 与原件逐字节相同。库索引因此记录原件 uid 与 payload 哈希，构建时把副本归一到 kit 定义，并把被引用的 kit 文档拉进同一次 IR，使界面包与库包在同一次运行里写出（一个包无法描述另一个包的组件）。跨包实例写成 `src` + `fileName` + `pkg`，目标须 `exported="true"`。
- **界面入口：** 产物里有一件「打开即见」的入口——fgui 的屏幕根组件；入口路径同时写进聚合清单 `entries` 与阶段报告的 `screen` 块。
- **资源身份：** 合并只认结构等价（九宫格角区与边区逐字节相等且 border 相同），禁止形状相似度加颜色容差；分组 `basis` 取组内最弱证据，强弱序 `phash` < `nine_slice_fingerprint` < `pixel_identical`。
- **人工项：** FairyGUI 工程能否被编辑器打开无法无人值守判定，只认 `06-fgui/closure.json` 的 `verified` 字面真值；生成命令不得覆盖已存在的人工记录。
- **确定性口径：** 同一份文档、同一组参数、同一个 `--project-root` 两次运行必须逐字节一致；FairyGUI 工程原地刷新，换引擎或换 `--project-root` 才会改变产物。
- **视觉真值分两层：** 整屏真值是 PSD 存盘时写入的合并图（`PSDImage.topil()`，`has_preview()` 为真时可用），无需 Photoshop；逐层真值才需要渲染器（本机只有 psd-tools；它画描边与三种叠加，不画投影/内外发光/斜面，白名单见 `uiir/smartobjects.py` 的 `SUPPORTED_EFFECTS`）。整屏比对是报告而非门禁。见 `docs/mozi/agent-notes/implemented/architecture/2026-10-27-fgui-zero-naming-screen-truth.md`。
- **知识层归属：** `docs/mozi/` 的托管部分归上游、升级时被覆盖，`docs/mozi/local/` 归本项目所有；技能是 checkout 里的符号链接，不随仓库分发。
