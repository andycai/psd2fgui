# MEMORY

> Agent 运行记忆：环境事实、工具怪癖与跨会话工作约定。本文件由目标项目拥有，`copy` 只写一次。

## 写什么

一行一条 `- **主题：** 内容`；只写源码、配置与文档里读不到的事实——必须设置的路径与版本号、环境变量名（不写值）、工具怪癖（`X 会怎样 -> 改用 Y`）、跨会话约定（这个项目里谁跑测试、提交前必须做什么）。

## 不写什么

需要事件叙事的教训（`现象 -> 正确做法`）归 [`LESSONS.md`](LESSONS.md)；方案权衡归 Agent Note；沟通人格与偏好归 [`USER.md`](USER.md)。同一个事实只落一处，冲突时以更具体的文件为准。

## 记忆

- **墨子接入：** 本项目按墨子 v2 接入，知识层在仓库根 `docs/mozi/`（发布命令 `copy -t .`），技能链接在 `.agents/skills` 与 `.claude/skills`（`link --profile unity`）；发布脚本只在 moziv2 checkout（`~/Workspace/github/andycai/moziv2`）里，本仓库不带副本。
- **`local/UNITY-GUIDE.md` 故意缺席：** 该指南托管在 moziv2 的 `local/` 清单里，本仓库不出 UGUI，所以删掉不装；`mozi.py status -t .` 会一直报 `missing docs/mozi/local/UNITY-GUIDE.md`，这不是漂移，别去 publish 补回来。
- **两个仓库互不相干：** 本仓库是 psd2fgui（只出 FairyGUI）；`../psd2ui` 是带 HTML/uGUI 三端的上游仓库。改本仓库时不要为了「保持一致」去读或同步上游代码——需要移植时单独一次 diff，且两边各自跑测试。
- **发布面一条 `status` 判完：** `python3 ~/Workspace/github/andycai/moziv2/mozi.py status -t .` 同时判知识层与两个 harness 槽（`.agents`/`.claude`）；`missing` 行按槽读即可。知识层自检脚本与 `doctor` 在手边的墨子 v6 里都已删除，形态靠 `docs/mozi/AGENTS.md` 自检那四条人工核。
- **技能是外部链接：** `docs/mozi` 归上游所有、由 `copy` 覆盖；`local/` 归本项目所有、上游只在下一次 `copy` 时提示 `stale`；`.agents/` 与 `.claude/` 被 `.gitignore` 忽略，改技能要改 checkout 源树，不在本仓库提交。
- **Skynet 规范不适用：** [`SKYNET-GUIDE.md`](SKYNET-GUIDE.md) 是上游按 seeded 发布的模板，本项目没有 skynet 服务端，读它会得到与任务无关的内容。它由 `copy` 维护，删掉下次发布还会重建，因此保留但不纳入上下文。
- **提交不带自动署名：** commit message 不加 `Co-Authored-By`、`Signed-off-by` 等自动署名行。
- **PATH 上多份同名全局工具：** 本机 `~/.local/bin` 排在 fnm 的全局 prefix 之前，`npm install -g` 装完后 `--version` 仍报旧版 -> 先 `which -a` 逐个 `readlink`，用真正生效副本所属 prefix 安装，或删掉遮蔽它的旧 shim。
- **npm install-scripts 拦截不等于故障：** 本机 npm 会拦截 postinstall 并提示 `--allow-scripts`，但自带 prebuild 的包（node-pty、sharp）不放行也能加载 -> 先 `require()` 实测原生模块，再决定要不要放宽脚本策略。
- **删旧副本前确认无进程依赖：** 正在运行的会话可能仍绑在旧副本上，直接删目录会打断它 -> 只删遮蔽 PATH 的符号链接、保留包目录本体，确认无依赖后再清理。
