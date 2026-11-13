# 整屏真值实验的存档

判据：[`../2026-10-27-screen-truth-criteria.md`](../2026-10-27-screen-truth-criteria.md)
实验记录：同名证据文档 `../2026-10-27-screen-truth-evidence.md`

两个目录都是 `psd2ui uiir ... --screen ...` 的原始输出，**没有删任何文件**：只做界面比对时
真值与报告都落在 `screen/`（`reference.png`、`<界面名>.json`、`<界面名>-diff.png`），
`render/` 归 `--render` 所有，因此这里没有逐层 PNG 需要清理。

重建命令（仓库根执行）：

```bash
# 候选：HTML 产物按设计分辨率 750x1334 截图
cd pyproject/tests/html && node screenshot.mjs html/demo ../../.mozi/artifacts/2026-10-27-screen-truth/html-demo.png && cd ../../..

# 真值 = screen/reference.png，与候选比对
uv run --project pyproject psd2ui uiir psd/demo.psd --project-root . \
  --out .mozi/artifacts/2026-10-27-screen-truth/html \
  --screen demo=.mozi/artifacts/2026-10-27-screen-truth/html-demo.png

# 同一真值，候选换成 psd-tools 整屏重画（答案已知的对照）
uv run --project pyproject psd2ui uiir psd/demo.psd --project-root . \
  --out .mozi/artifacts/2026-10-27-screen-truth/psd-tools \
  --screen demo=psd_tools
```
