# Agent Note: 为 PSD 解析项目建立 .gitignore 忽略边界

Status: implemented

## 问题

仓库此前没有任何 `.gitignore`，且尚无首个 commit。项目布局是「一份 PSD 源文件 + 四类生成产物」：

```
psd/demo.psd          唯一事实来源（手写，不可再生成）
html/demo/            由 PSD 生成的 HTML 页面
unityproject/         由 PSD 生成的 UGUI 工程（当前为空）
fguiproject/          由 PSD 生成的 FairyGUI 工程（当前为空）
artifacts/demo/       人工确认用的中间产物
```

解析链路按 `.mozi/artifacts/psd-to-html-implementation.md` 使用 `psd-tools` + `pillow` + `scipy`，并且必须建 venv（系统 pip 受 PEP 668 限制）。Unity 工程一旦首次打开，会自动重建 `Library/`、`Temp/`、`Logs/` 等目录。

没有忽略策略时，三类噪音会直接进入版本历史：本地 Python 环境与字节码、Unity 每次打开都会重建的缓存目录，以及指向外部仓库的工具链符号链接。而「哪些生成产物该入库」本身是一个没有唯一正确答案的取舍，需要固定下来，避免后续按直觉反复改动。

## 决策

新增仓库根 `.gitignore`，忽略边界按「是否由本地环境或工具链自动产生」判断，分九组：

1. **操作系统噪音**：`.DS_Store`、`._*`、`Thumbs.db` 等；
2. **编辑器 / IDE**：`.vscode/`、`.idea/`、`*~`；
3. **Python 解析链路**：`__pycache__/`、`.venv*/`、`venv/`、各类工具缓存；
4. **本地环境变量**：`.env`、`.env.*`；
5. **Unity 自动重建内容**：仅限 `unityproject/` 下的 `[Ll]ibrary/`、`[Tt]emp/`、`[Ll]ogs/` 等，以及 `*.csproj` / `*.sln`；
6. **代理工具链接线**：`.agents/` 与 `.claude/`；
7. **仓库内工作副本**：仓库根的 `.tmp/`。此项由 `psd2ui-core` 切片在实现期追加。原先把该目录挡在版本历史之外的规则来自**本机全局忽略配置**（`~/.gitignore_global` 里的 `*.tmp`），换一台机器克隆本仓库后该规则并不存在，工作副本就会被提交。第七组把这条边界收进仓库自身的配置文件。
8. **FairyGUI 编辑器本地状态**：`fguiproject/.objs/`。FairyGUI Editor 每次打开工程都会重写 `workspace.json`（库视图列宽、图标缩放、展开节点、打开过的文档），内容按机器与个人习惯变化，与服务端产物无关；入库只会在每次人工打开工程后产生无意义的 diff。工程本体（`.fairy`、`assets/`、`settings/`）保留入库。
9. **代码索引工具的本地数据**：仓库根的 `.codegraph/`。此项由用户在三端链路全部集成后指出（`git status` 中它作为未跟踪目录出现），并明确要求加入忽略策略。该目录由 codegraph 工具在仓库根建立，内含索引数据库 `codegraph.db`（实测 5.4 MB 二进制）与守护进程状态；其**自带的 `.gitignore` 已声明** `local to each machine, not for committing`，与本仓库的判定标准一致。目录按机器建立、按仓库内容重建，不需要保留骨架。

**明确不忽略生成产物。** `html/`、`unityproject/`、`fguiproject/`、`artifacts/` 下的内容保留入库；`psd/` 下的 PSD 是唯一事实来源，同样入库。

第 8 组是在三端产物全部入库、人工用 FairyGUI Editor 打开工程之后补的：那次打开让 `git status` 出现未跟踪的 `fguiproject/.objs/`。判定标准与前七组一致——该文件由编辑器按本机状态生成，删掉不影响工程，重新打开即重建。

第 6 组的依据是当时实测得到的目录结构：`.agents/skills/` 与 `.claude/skills/` 下的条目全部是指向 mozi checkout 的**绝对路径符号链接**，只有 `skills/` 目录本身由 harness 创建。也就是说这两个目录里没有任何本项目编写的内容，全部是可重新部署的工具链接线；而绝对路径链接一旦入库，在别的机器上必然断链。

2026-11-02 起有一个例外：`.agents/skills/mozi-psd2ui` 与 `.claude/skills/mozi-psd2ui` 是指向仓库内 `skills/mozi-psd2ui/` 的**相对**链接，技能实体已入库。本条忽略规则不变，例外与理由见 [项目自有技能放仓库根 `skills/`](2026-11-02-project-owned-skills.md)。

文件头部用注释写死了这条边界，并指向本 Note，目的是让后来者改 `.gitignore` 前先看到决策依据，而不是顺手把生成目录加进去。

## 曾考虑的替代方案

**忽略生成产物目录，把 PSD 当唯一可版本化输入。** 这是最主流的做法：产物可由生成器重建，忽略后仓库不会被生成文件污染，diff 也更干净。落选原因是当前 HTML 链路只覆盖了 `ARCHITECTURE.md` 三条链路中的一条，UGUI 与 FairyGUI 尚未实现，生成器还不具备「从 PSD 完整重建全部产物」的能力；此时把产物排除在版本历史外，一旦生成脚本损坏就没有任何可回退的基线。用户确认保留产物入库。日后生成器覆盖全部链路后，这条决策应重新评估——重新引入条件就是「产物可被完整重建」。

**直接照搬 Unity 官方 `.gitignore` 模板。** 官方模板面向通用 Unity 仓库，包含大量面向平台导出、Asset Store 工具和 IDE 集成的条目，在本项目里没有对应物。落选原因是它违反 [`AGENTS.md`](../../../../../AGENTS.md)「编码取向」一节的「最小必要」取向，且模板默认的忽略范围远大于「Unity 自动重建内容」，会连带排除本该入库的产物。

**只写最小规则（`.DS_Store` + `__pycache__`）。** 落选原因是忽略了 Unity 首次打开后的大量重建文件，而 `unityproject/` 正是本项目的主要输出目标之一，漏掉这类噪音的成本高于多加几行规则的维护成本。

**把 `.agents/` 与 `.claude/` 一并入库。** 这是本 Note 初稿采用的方案，落选原因见上：确认这两个目录里的条目都是指向另一个仓库绝对路径的符号链接后，入库等于把本机路径写进版本历史，并在其他机器上制造一批断链。此方案在本变更提交前就已放弃，故作为已否决的备选记录在此。需要区分的是「入库技能内容」与「入库指向技能的链接」：前者有价值，但那种情况下正确做法是把技能内容实体化到本仓库，而不是提交外部绝对链接。

## 后果

**收益**：本地 Python 环境、字节码、编辑器状态、Unity 重建缓存，以及指向 checkout 的外部绝对路径符号链接，都在首次 `git add` 时被挡住；忽略边界以注释形式内联在文件中，并链接到本 Note，后续改动有据可依。

**代价与风险**：忽略 `.agents/` 与 `.claude/` 意味着这些技能与代理定义不再随仓库分发。当前依据是它们可由 harness 工具链重新部署，但本 Note **没有验证「新环境仅凭本仓库就能恢复这套工具链」**；如果实际做不到，克隆方将拿不到技能。重新引入条件就是：确认工具链无法自动恢复，或者决定把技能内容实体化进本仓库（此时应提交真实文件而非外部链接）。上游技能仍按原样依赖工具链恢复；本项目自有的 mozi-psd2ui 技能已按后者实体化到 `skills/mozi-psd2ui/`，见 [项目自有技能放仓库根 `skills/`](2026-11-02-project-owned-skills.md)。

**Unity 规则的提前布置代价**：Unity 规则使用了 `unityproject/` 前缀并预写了 `[Ll]ibrary/` 等当前还不存在的路径——Unity 工程尚未生成。这是刻意的提前布置，代价是当 `unityproject/` 的实际位置或布局变化时这些规则会静默失效（git 对不存在的路径不报错），需要人工同步。

**已知的未覆盖面**：`.gitignore` 不处理文件权限位、行尾符和大文件；`psd/demo.psd` 约 975 KB，若后续加入更大的 PSD 源文件，需要考虑 Git LFS——本 Note 不为此做决定，等实际出现体积压力时另开记录。

**空目录不会入库**：`unityproject/` 与 `fguiproject/` 目前仍是空目录，Git 不跟踪空目录，首次提交后它们不会出现在仓库中。若需要保留目录骨架，得放置 `.gitkeep` 之类的占位文件；本次未添加，因为用户只要求忽略策略，且这两条链路的产物尚未真正生成。`artifacts/demo/` 已不再是空目录——`psd2ui-core` 切片已把解析阶段的中间产物写入其中。

**验证方式**：`git status --short` 在仓库根执行后，不应出现 `__pycache__/`、`.venv*/`、`.DS_Store`、`.agents/`、`.claude/` 之类的条目，同时应保留 `psd/`、`html/`、`.gitignore`、`AGENTS.md`、`.mozi/`；`git check-ignore -v <path>` 可逐条回溯某条忽略规则来自哪一行。已按 23 条应忽略路径 + 14 条应入库路径 + 6 条目录级检查双向验证通过。注意 `git check-ignore` 对符号链接内部的路径会报 `pathspec is beyond a symbolic link` 而无法判定，此时应改为校验链接所在的目录本身。仓库现已建立首个 commit，上述检查可随时执行。`.tmp/` 规则自身的验证命令为 `git check-ignore -v .tmp/demo/index.html`，期望输出指向仓库根 `.gitignore`，而非任何全局配置。`.codegraph/` 同理，验证命令为 `git check-ignore -v .codegraph/codegraph.db`；两者均已实测通过，且加入后 `git status --short` 不再出现该目录。
