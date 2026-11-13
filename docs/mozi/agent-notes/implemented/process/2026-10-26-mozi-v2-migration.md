# Agent Note: 把项目知识层从墨子 v1 迁到墨子 v2

Status: implemented

## 问题

项目此前按墨子 v1 接入：知识放在 `.mozi/knowledge/`（`rules/` 下的用户偏好与稳定规则、按五个分类拆分的 `lessons/`、`lessons-archive/`、`decisions/` 下的 Agent Note），技能是 23 个指向旧 mozi checkout 的符号链接，另有 2 份 agent 定义，入口 `AGENTS.md` 按 v1 的加载顺序指向 `.mozi/knowledge/README.md`。

墨子 v2 换掉的是整套形态，不只是路径：

- 知识层以**真实副本**发布到 `docs/mozi/`：`managed` 部分归上游、升级时被覆盖；`docs/mozi/local/` 的六份文件归目标项目所有，`copy` 只写一次。
- 决策记录改为 Agent Note，路径编码生命周期与类别，正文骨架固定（`## 问题` / `## 决策` / `## 曾考虑的替代方案` / `## 后果`），由 `docs/mozi/scripts/check.py` 机械检查。
- 教训改成一行一条，来源与执行者都是闭集，活跃条目 15 条上限、单条 200 字上限；`lessons/` 与 `lessons-archive/` 的目录拆分取消。
- 技能从 checkout 按 profile 发布，v1 的 `mozi-plan`、`mozi-build`、`mozi-commit`、`mozi-code-review` 等独立技能并入 mozi-mode 的 playbook。

只换技能链接而不迁内容，项目会同时存在两套知识入口：v2 的 `check.py` 判不了 v1 那棵树，v1 的入口还会继续把 agent 引向已不再被维护的路径。因此这次迁移的完成判据是「v1 树里每一份仍有效的知识都有 v2 归属，且旧树退役」。

## 决策

### 目标与 profile：知识层发到仓库根，技能发到两个 harness 目录

知识层用 `python3 ~/Workspace/github/andycai/moziv2/mozi.py copy -t .` 发布到**仓库根**，因此 `docs/mozi/`、`AGENTS.md`、`CLAUDE.md` 与 `.mozi/artifacts`、`.mozi/handoff` 都进版本历史。技能用 `link -t .agents --profile unity` 与 `link -t .claude --profile unity` 分别发布——两个 harness 目录当前都在用，v1 也同时维护了两份。

选 `unity` profile 的依据是项目用途：链路产物包含 UGUI 工程与 FairyGUI 工程，`ui-ugui`、`unity-cli`、`unity-pipeline` 与 `unity-mode` 都直接对应日常任务。`core` 不够用，`all` 只会多出与本项目无关的 `skynet-mode`。

### v1 知识逐类归位，不重写内容

- `rules/USER.md` 的 4 条偏好原样进 `local/USER.md`；`copy` 剪掉的「沟通人格」段按本项目改写后填回，因为它决定答复形态、且该节本就归项目所有。
- `rules/ARCHITECTURE.md` 的仓库布局与运行约定进 `local/ARCHITECTURE.md` 的「验证入口」与「稳定事实」，并把布局事实与运行约定补成一组稳定事实（阶段顺序、`manifest.json` 与 `run.json` 的分离、归一化写出、解析与分类分离、清单唯一写者、三端入口、资源身份、人工项、Unity 确定性口径、知识层归属）。
- `rules/GENERAL.md` 的四项编码取向（先想清再动手、最小必要、只改必须改的、目标驱动）没有对应文件，并入根 `AGENTS.md` 新增的「编码取向」一节——`AGENTS.md` 是 seeded、归项目所有，改动不会被升级覆盖。
- 环境类四条（提交不带自动署名、PATH 上多份同名全局工具、npm install-scripts 拦截、删旧副本前确认无进程依赖）与浏览器验收依赖进 `local/MEMORY.md`：它们是工具怪癖与跨会话约定，不是事件叙事。
- `lessons/` 的项目级教训压到 200 字内进 `local/LESSONS.md`，日期取 `git blame` 的提交日期，来源按事实归入闭集，执行者能指到测试的写 `test`、其余写 `无`。v1 工作区里那条未提交的编辑（改二进制容器前先读读取方）讲的是宿主机上另一个工具的会话日志，不是本项目发生过的错误，因此不进项目教训，改记进代理的跨会话记忆。
- 8 份 Agent Note 原样复制到 `agent-notes/implemented/{architecture,process}/`，路径与事实同步：所有验证命令加上 `--project pyproject` 并改到 `pyproject/` 下的路径（逐条核对目标存在）；`.mozi/work/` 下的产物路径改为 `.mozi/artifacts/`；v1 的 `validate_agent_notes.py` 检查命令由 `python3 docs/mozi/scripts/check.py notes` 取代。
- 计数类现状描述按 v2 的「正文不写现状计数」删掉：`.gitignore` 决策里「54 个条目中有 50 个是符号链接」这类句子改成规则本身，只留「`skills/` 下的条目都是指向 checkout 的绝对链接」。

### 两份 seeded 指南的处置

`copy` 按清单发布 6 份 `local/` 文件，除 USER、MEMORY、ARCHITECTURE、LESSONS 外还有 `UNITY-GUIDE.md` 与 `SKYNET-GUIDE.md`。两者都原样收到、项目未改过，但适用性相反：

- `UNITY-GUIDE.md` 与本项目相关——`ugui` 阶段要驱动 Unity，序列化资源与 `Assets/` 下的移动改名必须走 Pipeline。`docs/mozi/AGENTS.md` 的加载顺序是 managed 文件、项目改不动，指不到它，因此在 `MEMORY.md` 里加一条指针。
- `SKYNET-GUIDE.md` 与本项目无关（没有 skynet 服务端）。它归项目所有，理论上可删，但 `copy` 对 seeded 的规则是「缺失即写入」，删掉下一次发布还会重建，且 `status` 会一直报一项 `missing`。因此保留文件、在 `MEMORY.md` 注明不适用，让它不进入默认上下文。

### 退役与清理

删除 `.mozi/knowledge/` 整棵树；`.mozi/work/artifacts` 与 `.mozi/work/handoffs` 用 `git mv` 改到 `.mozi/artifacts` 与 `.mozi/handoff`（v2 声明的两个目录）；`.agents/agents/` 与 `.claude/agents/` 删除（v1 的 agent 定义，v2 无对应物）；两个 `skills/` 下的旧链接全部删除后重建。

`lessons-archive/` 的五个文件全为 `_暂无。_`，`knowledge/README.md` 与 `decisions/README.md` 的合同由 `docs/mozi/AGENTS.md` 与 `docs/mozi/agent-notes/README.md` 取代，三者都没有内容需要搬。

### 归位表

| v1 位置 | v2 位置 | 处理 |
| --- | --- | --- |
| `.mozi/knowledge/rules/USER.md` | `docs/mozi/local/USER.md` | 4 条偏好原样，沟通人格按项目改写 |
| `.mozi/knowledge/rules/ARCHITECTURE.md` | `docs/mozi/local/ARCHITECTURE.md` | 布局事实 + 稳定事实 |
| `.mozi/knowledge/rules/GENERAL.md` | 根 `AGENTS.md`「编码取向」 | 四项取向，附来源 |
| `.mozi/knowledge/lessons/1-environment-guardrails.md` | `docs/mozi/local/MEMORY.md` | 4 条环境类条目改成工具怪癖与约定 |
| `.mozi/knowledge/lessons/{3,4,5}-*.md` | `docs/mozi/local/LESSONS.md` | 8 条压缩到 200 字内 |
| `.mozi/knowledge/lessons/2-context-gaps.md` | — | 全为空，无内容 |
| `.mozi/knowledge/lessons-archive/` | — | 五个文件全为空 |
| `.mozi/knowledge/decisions/implemented/architecture/`（7 份） | `docs/mozi/agent-notes/implemented/architecture/` | 原样迁移，同步路径事实 |
| `.mozi/knowledge/decisions/implemented/process/`（1 份） | `docs/mozi/agent-notes/implemented/process/` | 同上 |
| `.mozi/knowledge/{README.md,decisions/README.md}` | `docs/mozi/{AGENTS.md,agent-notes/README.md}` | 合同由 v2 文档取代 |
| `.mozi/work/artifacts/`、`.mozi/work/handoffs/` | `.mozi/artifacts/`、`.mozi/handoff/` | `git mv` |
| `.agents/agents/`、`.claude/agents/` | — | 删除，v2 无 agent 定义 |
| `.agents/skills/`、`.claude/skills/`（23 个 v1 链接 + 2 份 agent 定义） | 同名目录（`unity` profile 10 项） | 删除后重建 |
| `copy` 新发的 `local/UNITY-GUIDE.md` | `docs/mozi/local/UNITY-GUIDE.md` | 保留，`MEMORY.md` 加指针 |
| `copy` 新发的 `local/SKYNET-GUIDE.md` | `docs/mozi/local/SKYNET-GUIDE.md` | 保留但标注不适用 |

v1 的教训与 v2 归属：`lessons/` 下共 12 条，其中 4 条环境红线改写成 `MEMORY.md` 的工具怪癖与约定（提交不带自动署名、PATH 上多份同名全局工具、删旧副本前确认无进程依赖、npm install-scripts 拦截不等于故障）；8 条项目级教训进 `LESSONS.md`——裁剪不改变布局盒、叠两次不等于叠一次、断言要锚定用户可见结果（执行者 `test`），符号链接让路径判断失真、计划 DoD 写规则不写样例值、名称不足以作依据、集成按提交序列而非首个提交、别对将扩展的集合做精确相等断言（执行者 `无`）。工作区里另有一条未提交的编辑，讲宿主机上另一个工具的会话日志，按「教训只来自本项目真实错误」不进本项目。

## 曾考虑的替代方案

**保留 v1 知识树，只把技能换到 v2。** 落选原因是两棵树并存时没有单一权威：v2 的 `check.py` 只能判 `docs/mozi/`，v1 的入口又继续把 agent 引向旧路径；谁更新、谁被读，取决于 agent 恰好打开了哪个文件。

**把知识层发布到 `.agents/docs/mozi/`（文档里给 Claude Code / 其余 harness 的标准目标）。** 落选原因是 `.agents/` 与 `.claude/` 被本项目 `.gitignore` 忽略，而知识层归项目所有、应当随仓库分发；发进去等于让项目的知识只有本机能读到。文档给的目标目录面向「知识层由工具链持有」的接入方式，本项目要的是「知识进版本历史」。

**v1 通用教训（fnm、npm）直接丢弃，只留项目自己的。** 落选原因是它们仍在影响本机操作：`npm install -g` 之后命令报旧版会再次把人带进同一个坑。它们改成 `MEMORY.md` 的工具怪癖后仍然可检索，代价只是从「教训叙事」降为「一行事实」。

**把 `rules/GENERAL.md` 整个文件搬进 `local/` 作为第五个知识文件。** 落选原因是 v2 的发布面双向核对清单：`docs/mozi/` 下出现清单未声明的文件就是 `foreign`，`status` 会报错。塞进已有的某份文件比新增一份不被清单承认的文件诚实。

**让 `local/` 各份文件保持 `copy` 写出的空模板，内容按需再补。** 落选原因是迁移档口是唯一能确定「哪条知识来自 v1、落在哪」的时刻；跳过这一步，v1 树删除后内容就只剩 git 历史。

**把 8 份决策合并成一份「v1 架构汇总」。** 落选原因是这些记录各自回答一个独立决策，且互相有相对链接；合并会让每份的「曾考虑的替代方案」失去主体，也破坏 v2 要求的「一份记录持有一个决策」。

## 后果

**收益**：项目有了单一知识入口——`docs/mozi/AGENTS.md` 定加载顺序，`local/` 下的项目自有文件载项目事实，`agent-notes/` 载决策，全部由 `check.py` 校验形态；v1 的知识没有丢，每一条都能在新树里指到落点；技能集合从 23 个降到 10 个，只保留与本项目任务匹配的部分；`.mozi/` 下的过程产物回到 v2 声明的两个目录，路径不再需要解释。

**代价**：知识层现在由「上游托管部分 + 项目自有部分」拼成，升级时 `copy` 会覆盖 `docs/mozi/AGENTS.md`、`agent-notes/` 各层说明与 `check.py`，改这三处必须回上游仓库；教训被压到 200 字内，细节只能在 Agent Note 里找；根目录多出 `CLAUDE.md`，且 `.agents`/`.claude` 与仓库根各持一部分发布面，`status`/`doctor` 的 missing 行需要按目标解释。

**已知风险**：`uv run --project pyproject psd2ui ...` 与 `pytest` 命令是在迁移当时实测可用的；仓库根的 `skills/` 未发布，`doctor -t .` 会报 11 项技能缺失——这不是漂移，而是技能按 harness 目标发布的结果，判断发布面要看 `status -t .agents` 与 `status -t .claude`。`local/USER.md` 的沟通人格是 v1 上游文本的项目化改写，不是用户逐字写下的人格，用户可随时覆盖。

**未覆盖**：文档里的 `README.md` 尚未提到墨子 v2 的加载顺序与知识层位置；本记录不覆盖 `docs/PSD转FairyGUI工程规范_v1.md` 这类领域文档的归档判断。

## 验证

- `python3 docs/mozi/scripts/check.py`：全部通过（含本记录在内 47 项）。反向检查在 `/tmp` 副本上做过：把一条教训的来源改成闭集外的值、把一个相对链接指向不存在的文件，两条都报 `FAIL`，说明这一项不是空转。
- 发布面判定不靠 `status` 的退出码。`status` 只要有任何 `missing` 就退出 1（`mozi.py` 的 `drift` 把 `missing`/`differs`/`foreign`/`broken` 与目录漂移并在一起判），而按 harness 分开发布知识层与技能时两边必然各有一批预期缺失，所以退出码在这里恒为 1，不能当判据。实际判据是：`differs`、`foreign`、`broken`、`retired` 残留、未声明文件全为 0，且 `missing` 的每一项都能归到预期的那一类。
  - `status -t .`：`same 16、missing 11、differs 0、foreign 0、broken 0`；11 项缺失全是仓库根 `skills/`，与清单 `unity` profile 的技能表逐项吻合。
  - `status -t .agents` 与 `-t .claude`：各 `same 10、missing 16、differs 0、foreign 0、broken 0`；16 项缺失是 `managed` 里的知识层条目与 `.mozi/` 目录，与这两处目标无关。
- `link -t .agents --profile unity` 与 `-t .claude --profile unity`：各 `链接 10 项`。核对方式是用 `os.path.realpath` 逐个解析 10 个条目，全部落在 moziv2 checkout 内；旧 checkout 路径在三个入口文件与 `docs/mozi/` 内无命中；断链数 0。
- 路径核对：迁移后的 8 份记录里出现的每个 `pyproject/` 路径都用 `Path.exists()` 逐条验证存在（`pyproject/scripts/*`、`pyproject/tests/*` 全部命中）。
- 退役核对：`find .mozi -type f` 只剩 `.mozi/artifacts` 与 `.mozi/handoff` 下的产物；`.mozi/knowledge` 不再存在；`grep -r` 在 `docs/mozi/`、根文档与 `.gitignore` 里不再命中 `.mozi/work`、`.mozi/knowledge`、旧 checkout 路径与 v1 技能名。唯一命中来自本记录自身——它必须点名被删除的机制（`.mozi/artifacts`、`.mozi/handoff` 里的历史计划与交接按「保留时代语境」不改）。
- 上游同步：迁移后 moziv2 又推进了两个提交，其中 `docs/mozi/AGENTS.md` 的正文有改动，`status -t .` 因此报 `differs 1`；重跑一次 `copy -t .` 即恢复 `differs 0`（`overwrite:` 一条）。这条路径本身就是升级方式：managed 文件不手工改，改了会被下次 `copy` 覆盖。
- 内容不丢：8 份记录用 `git show HEAD:…` 与迁移后的文件逐份比对，行数全部相等，固定章节序列逐份一致，diff 只有路径与计数类事实。
- `.gitignore` 的改动逐条验证：注释里指向本 Note 的路径与 `git check-ignore -v` 的输出一致；新加的 `fguiproject/.objs/` 一条由 `git check-ignore -v fguiproject/.objs/workspace.json` 确认命中，`git status --short fguiproject` 随之不再出现该目录（这条与迁移无关，是迁移期间发现的编辑器本地状态，判定依据记在 `.gitignore` 决策里）。
- 代码面未改动：`git status` 的变更全部落在 `AGENTS.md`、`CLAUDE.md`、`.gitignore`、`docs/mozi/` 与 `.mozi/` 下的移动，`git status --porcelain -- pyproject fguiproject unityproject html psd artifacts` 里没有本次引入的差异（只有一条与本记录无关的未跟踪残留 `fguiproject/.objs/`）。
