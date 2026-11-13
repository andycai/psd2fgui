# Agent Note: 项目自有技能放仓库根 `skills/`

Status: implemented

## 问题

`.agents/` 与 `.claude/` 整体被忽略（见 [为 PSD 解析项目建立 .gitignore 忽略边界](2026-09-10-gitignore-ignore-policy.md)），其中条目全部指向 moziv2 checkout 的绝对符号链接。结果是仓库里没有任何**本项目编写且可发现**的代理知识：新会话知道怎么用 mozi 的技能，却不知道 psd2ui 自己怎么用——命令入口、两条链路（build / uiir）、产物契约、人工项与验收命令分散在 `USAGE.md`、`docs/psd-spec.md`、`docs/mozi/local/ARCHITECTURE.md` 三处，每次都要重新拼。

上一份忽略策略记录预留的重新引入条件正是「决定把技能内容实体化进本仓库」，本记录落实这一条。

## 决策

- 项目自有技能的内容放仓库根 `skills/<name>/SKILL.md`，**入库**、随仓库分发、可评审。
- `.agents/skills/<name>` 与 `.claude/skills/<name>` 用**相对**符号链接指向 `../../skills/<name>`，只负责让 harness 发现；两个目录仍被 `.gitignore` 忽略，新克隆执行一次 `ln -s ../../skills/<name>` 即可恢复，不产生绝对路径断链。
- 首个技能是 `skills/mozi-psd2ui/SKILL.md`：链路选择表、六条配方、硬规则、证据等级。它只是 `USAGE.md` 与 `docs/psd-spec.md` 的**检索层**，不复制参数表与词表；权威仍在原文档，技能内以相对链接指向它们。
- 技能名带 `mozi-` 前缀，与上游 mozi 系列技能同一命名空间，一眼可分「谁写的」；frontmatter 的 `name` 必须与目录同名，改名要同时改三处（目录、`name`、两个链接）。
- 该技能写 `disable-model-invocation: true`：只在用户显式调用时加载，不靠 `description` 自动触发。理由是本技能的动作会写出 `html/`、`unityproject/`、`fguiproject/` 与 `artifacts/` 等仓库级产物，不应由一句路过的提及触发。
- 上游 moziv2 的技能照旧走外部链接，本项目不改它们的措辞，只追加自己的技能。

## 曾考虑的替代方案

**直接写进 `.agents/skills/mozi-psd2ui/`。** harness 天然发现，实现最省。落选原因：该目录被忽略，技能不进版本历史，换机器即丢失；且会把「本项目编写的知识」混进「指向外部 checkout 的链接」这一既有语义里。

**在 `.agents/skills/` 与 `.claude/skills/` 各放一份实体拷贝。** 落选原因：同一内容两份，必然漂移；两个相对链接指向同一实体目录只需维护一处。

**只入库 `skills/`、不加链接。** 落选原因：部分 harness 只扫 `.agents/skills` 与 `.claude/skills`，技能等于不可见。

**把技能内容并进 `USAGE.md`。** 落选原因：会把「人读的使用指南」与「代理的操作纪律」混成一篇，且 harness 无法按需加载。

## 后果

**收益**：新会话在仓库内即可发现 psd2ui 技能；内容可评审、可版本化；链接用相对路径，仓库换目录不断。

**代价**：仓库新增一个顶层目录；`.gitignore` 记录的「这两个目录里没有本项目内容」一句需要例外说明，已在原记录中同步。

**风险**：`moziv2 mozi.py link/publish` 若整目录重写 `.agents/skills`，这条相对链接可能被删除，恢复动作是重跑 `ln -s ../../skills/mozi-psd2ui .agents/skills/mozi-psd2ui`。验证命令：`ls -l .agents/skills/mozi-psd2ui .claude/skills/mozi-psd2ui`。

**已知缺口**：技能里引用的命令与路径会和 `USAGE.md`、`pyproject/scripts/` 漂移，目前没有机械检查，判决留在复审。漂移的最小判据是技能里的每条命令能直接跑通；`docs/mozi/AGENTS.md` 的「知识层自检」第一条（相对链接打得开）覆盖链接部分，不覆盖命令。
