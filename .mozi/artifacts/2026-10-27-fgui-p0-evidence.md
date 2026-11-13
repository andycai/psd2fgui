# FGUI 零命名链路 P0 交付证据

候选：`85074e86e1506f2647a4338ae2e6ef3e3d838d48`（B 段独立复验对象）
基点：`49501beaf3eb6d106d7c3c0a153a76e4b38a4643`
判据：`.mozi/artifacts/2026-10-27-fgui-p0-criteria.md`

> 本文件记录**实测**输出，命令可重跑。门禁状态见文末：**降级交付**，
> 原因与缺口逐条列出，不冒充 `grade=full`。

## A 段（作者自测）

```bash
cd pyproject && uv run pytest tests/uiir -q
# 122 passed in 36.39s（本机有 Tools/psd2fgui-master/test/test.psd 语料）
# 干净 checkout 无该 10MB 语料时：118 passed, 4 skipped
```

全仓既有失败与本切片无关，数量在改动前后一致（65 项，均为 `tests/e2e`、
`tests/assets`、`tests/fgui/test_evidence.py`、`tests/parse/test_layout.py`
的既有红：`stream` 相关报错与编辑器版本漂移）：

```bash
cd pyproject && uv run pytest -q 2>&1 | grep -E '^(FAILED|ERROR)' | wc -l   # 65
cd pyproject && uv run pytest -q 2>&1 | grep -E '^(FAILED|ERROR)' | grep uiir  # 空
```

## c1 语料与错误码

| 错误码 | fixture | 出口 |
| --- | --- | --- |
| `LAYER_ID_MISSING` | `partial_lyid_psd`（删掉一层的 `lyid`） | 真实 CLI 退出 1 |
| `LAYER_ID_DUPLICATE` | `duplicate_lyid_psd`（把两层改成同一个 id） | 真实 CLI 退出 1 |
| `MARKER_CONFLICT` | `marker_conflict_psd`（`#btn #list`） | 真实 CLI 退出 1 |
| `SCREEN_AMBIGUOUS` | `ambiguous_screen_psd`（`#screen` 外残留内容） | 真实 CLI 退出 1 |
| `EFFECT_UNSUPPORTED` | `adjustment_psd`（真实 `Invert` 调整层） | 真实 CLI 退出 1，码集合只含该码 |
| `LINK_SCOPE` | 库根裸文件 / 跨模块共享嵌入 SO | `build.ownership` 报错 |
| `ID_COLLISION` | 哈希退化为常量的桩 | `ItemIdCollision` → 诊断 |
| `LINK_MISSING`/`LINK_CYCLE`/`LINK_DEPTH` | 注入链接的文档 | `build.scan_links` 报错 |
| `SO_UNREADABLE`/`SO_OWNER_CONFLICT` | 桩对象 / 双文档注入 | `read_smart_object`、`build.ownership` |
| `SCREEN_NAME_CONFLICT` | 两个同名界面 | `screens.check_names` |

真实语料枚举（**实测**）：

```bash
uv run --project pyproject psd2ui uiir psd/demo.psd --check --project-root .
# 1 个界面，1 个包，50 个节点，0 个组件 / demo -> demo (canvas)
# 注意 --check 与 --out 互斥（同时给出是用法错误，退出 2）

uv run --project pyproject psd2ui uiir Tools/psd2fgui-master/test/test.psd --out /tmp/y --project-root .
# 1 个界面，1 个包，43 个节点，2 个组件
# IR：references 5 条、组件定义 2 条，与 psd-tools 直接数出的 5 实例 / 2 uid 一致
```

## c5 渲染与两条基线

```bash
uv run --project pyproject psd2ui uiir psd/demo.psd --out /tmp/fin/demo \
  --project-root . --backend photoshop --render
# 退出 0；diagnostics.json counts={'error': 0, 'warning': 8}，码只有 RENDER_FALLBACK
# manifest.json: backend=psd_tools（记录实际产出像素的后端，不是被请求的 photoshop）
#                blocked=false, ok=true
```

确定性（**实测**）：同一命令两次输出 `diff -r` 无差异。

基线 A 自比（**实测**）：`--baseline-a <上一次 render>` 退出 0，`"passed": true`。
基线 A 超差（**实测**，`test_a_failed_baseline_blocks_without_pretending_to_be_a_clean_run`）：
退出 1，`diagnostics.json` 含 `BASELINE_STALE`，`manifest.json` 的 `blocked=true`、`ok=false`。

## 门禁状态：降级交付

`grade` 不能记 `full`：本轮用了 3 次审查/修复循环，超过 `gate.py` 的
`MAX_FIX_ROUNDS=2`，B 角色也重派过一次（`MAX_REDISPATCH=1`）。因此不跑
`gate.py check` 的完整门禁，也不冒充通过。

已获得的独立意见：

- C0（候选 `7fef203`）：13 条 finding（1×P1、12×P2），全部处置并逐条补了回归测试。
- C1（候选 `d0e5aa7`→`7eeba93`）：10 条（1×P1、9×P2），全部处置。
- C2（候选 `61c3206`）：4 条 P2，全部处置（其中 `ID_COLLISION` 一条是真实缺陷：
  第一版碰撞兜底会跨组产出重复 id，已改为定宽再哈希 + 有界重试 + 报错）。
- B0（候选 `7fef203`）：c1 判 FAIL（错误码 fixture 覆盖不足），据此补齐了 6 个
  经真实 CLI 的 fixture；其余判据 PASS。
- B1（候选 `61c3206`）：因中间态存在无界重试（已修）而挂起被中断，无结论。
- B2（候选 `9ec453f`）：c1 判 FAIL 并指出一个真实缺陷——调整层测试**因错误原因变绿**
  （退出 1 实际来自 `LAYER_ID_DUPLICATE`，`EFFECT_UNSUPPORTED` 从未触发）。复核后确认
  根因更深：psd-tools 的 `layer.kind` 按子类命名（`invert`/`curves`…），所以
  `kind == "adjustment"` 这个判据永不成立——调整层会被当成普通图片导出。已改为
  `isinstance(layer, AdjustmentLayer)`，并换成能真正产出调整层的 fixture（对已有图层
  打 `Tag.INVERT` 标记后存盘，重开即得 `Invert` 实例），断言码集合恰为
  `{"EFFECT_UNSUPPORTED"}` 而不是只看退出码。

**缺口（未验证，标 `推断` 或 `猜测`）**：

1. 最终候选 `9ec453f` 没有独立的 B 段完整复验：预算耗尽。已验证的是同一份代码
   在 `61c3206` 上的 B/C 结论加上其后的 4 条 P2 修复，修复本身有回归测试。
2. 真 Photoshop 后端从未运行（本机未安装）；基线 B 只用 psd-tools 自比目录验证了
   排名逻辑，与 PS 的实际漂移未测。
3. 无「真实链接智能对象」语料：psd-tools 写不出合法的链接 SO，只有 PS 能产出；
   `LINK_*`/`SO_*` 的端到端路径靠注入对象与 build 级测试。
4. 画板路径只在伪文档上验过（psd-tools 能读 `Artboard` 但写不出 `ARTBOARD_DATA`）。
5. 跨模块 `LINK_SCOPE` 规则按多模块写就，但一次构建只加载一张模块 PSD，本阶段不可达。
6. `layer_id` 在 PS 自己存盘后的稳定性只验了 psd-tools 往返。

## 附带发现（本切片未修，属既有代码）

旧链路的 `parse/degrade.py:40` 有同一个判据错误：`if kind == "adjustment"`。实测
（`degrade.detect` 对一个真实的 `Invert` 调整层返回 `None`，节点被判成 `kind='pixel'` 且
`degraded_nodes` 为空）。后续实测修正了症状描述：`numpy()` 不施加调整效果，它的返回值取决于
该层记录里还残留什么——带源像素时返回**陈旧像素**，剥空通道（Photoshop 真正写出的形态）时
返回 `None`，下游 `None * 255` 抛 `TypeError`。两种形态都不会得到正确结果，也都不会在清单里
留痕。这不在 P0 允许改动的范围内
（「P0 明确不做：不改 HTML/UGUI；不替换现有 fgui 生成器」），因此当时只记录，未修改。

**后续**：该缺陷已按 bug-fix 流程单开一条修复，见
`.mozi/artifacts/2026-10-27-parse-degrade-adjustment-evidence.md`。修复过程还暴露出同一根因的
第二、第三个形态（`FillLayer` 同类；位图是整幅画布而 bbox 报 0x0，导致 03-assets 拒绝节点），
以及一条必须写明的限制：这类图层的降级位图**整幅全透明**（实测 `alpha.max() == 0`），
降级只买到「不崩溃且留痕」，不买到「视觉正确」。

## B 段独立复验（预算外补跑，候选 `85074e8`）

由独立 agent 在干净 worktree（复制了 10MB SO 语料）上用真实 CLI 复验，9 项全 PASS：

| 项 | 结论 | 关键实测 |
| --- | --- | --- |
| c1 语料枚举 | PASS | demo `1 界面/1 包/50 节点/0 组件`；test.psd `1 界面/1 包/43 节点/2 组件`，IR `references=5`、SO 组件 `2`，与 psd-tools 直数的 5 实例 / 2 distinct uid 三处自洽 |
| c1 错误码 | PASS | 自造 5 个 fixture 经真实 CLI 各退出 1，且 `diagnostics.json` 码集合**恰为单码**：`LAYER_ID_MISSING`/`LAYER_ID_DUPLICATE`/`MARKER_CONFLICT`/`SCREEN_AMBIGUOUS`/`EFFECT_UNSUPPORTED`；`ok.psd` 退出 0 码集空 |
| c2/c3 身份 | PASS | 内存插入兄弟、存盘往返、隐藏一层、改名后，既有 uid 均不漂移 |
| c3 改名迁移 | PASS | 退出 0，报 `DOC_RENAMED`，`manifest.renames` 记 `from/to/path/sha256`，`docs` 只剩新 key |
| c4 `--check` | PASS | 坏 fixture 退出 1，目录零新产物 |
| c5 渲染回退 | PASS | 8 条 `RENDER_FALLBACK`，`lost_styles=[BevelEmboss,DropShadow,GradientOverlay,InnerGlow,OuterGlow]`；`manifest.backend=psd_tools`（不是请求的 photoshop） |
| 确定性 | PASS | 两次运行 `diff -r` 无输出（含 38 张 PNG） |
| 基线 A | PASS | 篡改一图后退出 1，`BASELINE_STALE` + `offenders=[psd/demo:layer:377]`，`manifest.blocked=true/ok=false`；自比对照组退出 0 |
| 基线 B | PASS | 退出 0 不阻断，`ranking` 38 条降序，`unmatched=0` |

B 段同时指出本文件两处笔误（候选号滞后、示例命令 `--check` 与 `--out` 同用），已在本轮修正。

**仍未闭合**（B 段原话，保留不改）：桩驱动码 `LINK_*`/`SO_*`/`SCREEN_NAME_CONFLICT`/`ID_COLLISION`
无真实 PSD/CLI fixture；`ASSET_MISSING`/`INVALID_XML`/`MANUAL_CONFLICT` 与 16 个警告码在
`uiir` 源码里从不发射（只在白名单）；「同一 uid 双定义」与「包依赖无环」需真实库链接布局才能用
CLI 复现；基线 B 的「photoshop 侧」是 psd-tools 自比目录，非真实 PS 导出。
