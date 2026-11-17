#!/usr/bin/env bash
# 把 `uiir_fgui_demo.psd` 拆成三份：两份界面、一份库。
#
# 那份稿子是标记语言的演示稿，也还写着旧模型的形状：一张 1920×1080 的画布上放两个
# `#screen` 组、两个 `#lib` 组。新模型里一份 PSD 就是一个包一屏，`#screen`/`#lib`
# 不再声明任何东西（`uiir/roles.role_of` 只看路径），所以这份稿子在 `--engine ir` 下
# 只能出一屏，`Common` 里的组件永远是本地组 —— 屏里那三个「引用」不可能是实例
# （实测：拆分前 0 个引用，拆分后 1 个 `identical` 实例带着 `#override=title`）。
#
# 三个输出：
#
#   art/screens/Main.psd                 Main 的内容 + 画布底色 → 包 `Main`
#   art/screens/Popup.psd                Popup 的内容，画布裁到 640×400 → 包 `Popup`
#   art/library/uiir-demo/uiir-demo.psd  图标按钮、卡片 → 包 `uiir-demo` 的组件
#
# 旧模型的两个声明组（`#screen`/`#lib`）在这里被**解开**：屏是整张画布，不是画布上
# 的一个组。`临时参考`（一块草稿）跟 `Background` 一起留在 Main —— 它们在 Main 的
# 画布上，也就属于 Main 那一屏。
#
# `纯图` 跟着 `Common` 进库但**不是组件**：库里只有顶层组与智能对象是组件，散层
# 不算（`psd2ui library` 实测数到 2 个组件，不是 3 个）。
#
# 源稿在提交 `9132348` 之后已删除。要重跑，先从历史里取回来：
#
#     git show 9132348:art/screens/uiir_fgui_demo.psd > /tmp/pre-split.psd
#     scripts/split_uiir_fgui_demo.sh /tmp/pre-split.psd
#
# 用法：scripts/split_uiir_fgui_demo.sh [源稿]
set -euo pipefail

SRC="${1:-art/screens/uiir_fgui_demo.psd}"
MAIN="art/screens/Main.psd"
POPUP="art/screens/Popup.psd"
KIT="art/library/uiir-demo/uiir-demo.psd"
cd "$(dirname "$0")/.."

[ -f "$SRC" ] || {
  echo "找不到源 PSD: $SRC" >&2
  echo "源稿已随提交 9132348 删除；见本脚本头部说明。" >&2
  exit 2
}
mkdir -p "$(dirname "$KIT")"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

CMDS=()
drop() { CMDS+=(--cmd layer.delete --params "{\"layer\":\"$1\"}"); }
ungroup() { CMDS+=(--cmd layer.ungroupLayers --params "{\"layer\":\"$1\"}"); }
crop() {
  CMDS+=(--cmd image.crop --params "{\"x\":0,\"y\":0,\"width\":$1,\"height\":$2}")
}
rename() { CMDS+=(--cmd layer.renameLayer --params "{\"layer\":\"$1\",\"name\":\"$2\"}"); }

# 每次运行都从源稿重新开始，所以三次删除互不影响，名字可以照用。
CMDS=()
drop 'Common #lib'
drop 'Popup #screen'
ungroup 'Main #screen'
# 两个标记示例：`#comp` 让这个组单独成为组件，`#group` 让这个组以高级组的形式
# 留在产物里（docs/psd-spec.md 2.4.11 / 2.4.16）。其余组不写标记，导出时被看穿。
rename '组件组' '组件组 #comp'
rename 'Header' 'Header #group'
# `临时参考` 里那句备注写的是旧模型（组要带包标记），改成现在的事实。按 id 引用：
# `type.edit` 的按名查找会把嵌套层解析到外层组（实测 `备注` → `临时参考`），而这个
# 源稿已不在仓里（见头部），它的 lyid 是固定的。
CMDS+=(--cmd type.edit --params '{"layer":94,"text":"这一组是普通组：发布后组消失，子层平铺到父级"}')
photocraft-cli run "$SRC" "${CMDS[@]}" --out "$TMP/main.psd"

CMDS=()
drop 'Background'
drop 'Common #lib'
drop 'Main #screen'
drop '临时参考'
ungroup 'Popup #screen'
crop 640 400
photocraft-cli run "$SRC" "${CMDS[@]}" --out "$TMP/popup.psd"

CMDS=()
drop 'Background'
drop 'Main #screen'
drop 'Popup #screen'
drop '临时参考'
ungroup 'Common #lib'
crop 240 140
photocraft-cli run "$SRC" "${CMDS[@]}" --out "$TMP/kit.psd"

mv "$TMP/main.psd" "$MAIN"
mv "$TMP/popup.psd" "$POPUP"
mv "$TMP/kit.psd" "$KIT"
echo "写出：$MAIN"
echo "写出：$POPUP"
echo "写出：$KIT"
