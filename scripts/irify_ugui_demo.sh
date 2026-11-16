#!/usr/bin/env bash
# 把 ugui-demo 的 10 个 v1 控件做成路径包模型下的库 + 屏（§7b）。
#
# 源稿 `art/screens/ugui-demo.psd` 是 v1 回归语料：`BlueBt.btn`、`ScrollView.sv`、
# `ref ButtonBule` 这类点后缀，还有四十来个 parse/classify 测试逐层断言它的图层名与
# 结构。它**不被修改**；本脚本从它生成两份新文件：
#
#   art/screens/ugui-kit-demo.psd          迁移后的界面（后缀换标记 + 按钮补 @down）
#   art/library/ugui-kit/ugui-kit.psd      控件搬进库，一个顶层组一个组件
#
# 三件事：
#
#   1. 后缀换成标记：`.btn`→`#btn`、`.sv`→`#scroll`、`.sld`→`#slider`、`.tg`→`#toggle`、
#      `.ipt`→`#input`、`.dpd`→`#combo`；其余 v1 类型后缀（`.bg` `.tmptxt` `.img` …）删掉。
#   2. 按钮补 `@up`/`@down`：源稿只有一种外观，`@down` 是 `@up` 的副本压暗 60
#      （`image.adjustments.brightnessContrast`）。**这是合成出来的按下态，美术应替换**；
#      没有它就不会生成按钮控制器（`wire_states` 只给带状态的组件挂控制器）。
#   3. 控件从屏里搬进库、变成组件；屏里留内容完全一致的副本，构建时按内容识别成实例。
#
# 两个输出由同一段改名得到，所以屏里的副本与库里的定义逐字节相同 —— 这是三层识别里
# 「内容一致」那一层的成立条件，不是巧合。
#
# 用法：scripts/irify_ugui_demo.sh
set -euo pipefail

SRC="${1:-art/screens/ugui-demo.psd}"
SCREEN="${2:-art/screens/ugui-kit-demo.psd}"
KIT="art/library/ugui-kit/ugui-kit.psd"
cd "$(dirname "$0")/.."

[ -f "$SRC" ] || { echo "找不到源 PSD: $SRC" >&2; exit 2; }
mkdir -p "$(dirname "$KIT")"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

# 图层 id 取自源文件的图层树（photocraft-cli info），源文件不变则 id 不变。
CMDS=()
add() { CMDS+=(--cmd "$1" --params "$2"); }
name() { printf '{"layer":%s,"name":"%s"}' "$1" "$2"; }
into() { printf '{"layer":%s,"target":%s,"position":"into","copy":true}' "$1" "$2"; }
# 搬到顶层：target 2 是源文件最上面那层 BgColor，放到它上面就是根的第一位。
# （同一次运行里源文件不变，所以 2 一直是它。）
lift() { printf '{"layer":%s,"target":2,"position":"above"}' "$1"; }

# 一个按钮的背景：在组内复制一层成 @down，压暗后隐藏。
# $1 组 id，$2 背景层 id，$3 背景层现在的名字，$4 副本要叫的名字前缀
downs() {
  add layer.moveTo   "{\"layer\":$2,\"target\":$1,\"position\":\"into\",\"copy\":true}"
  add layer.setProps "{\"layer\":\"$3 copy\",\"name\":\"$4@down\"}"
  add layer.select   "{\"layer\":\"$4@down\"}"
  add image.adjustments.brightnessContrast '{"brightness":-60}'
  add layer.setProps "{\"layer\":\"$4@down\",\"visible\":false}"
}

vocabulary() {
  # 三个按钮：@up/@down 两种外观 + 文字槽位
  downs 6  4 ButtonBlack  ButtonBlack
  add layer.moveTo   "$(into 5 6)"
  add layer.setProps '{"layer":"TMPButton copy","name":"TMPButton@down"}'
  add layer.setProps '{"layer":"TMPButton@down","visible":false}'
  add layer.setProps "$(name 4 ButtonBlack@up)"
  add layer.setProps "$(name 5 'TMPButton@up#slot=title')"
  add layer.setProps "$(name 6 'BlackBt#btn')"

  downs 9  7 ButtonBule  ButtonBule
  add layer.moveTo   "$(into 8 9)"
  add layer.setProps '{"layer":"ButtonTxt copy","name":"ButtonTxt@down"}'
  add layer.setProps '{"layer":"ButtonTxt@down","visible":false}'
  add layer.setProps "$(name 7 ButtonBule@up)"
  add layer.setProps "$(name 8 'ButtonTxt@up#slot=title')"
  add layer.setProps "$(name 9 'BlueBt#btn')"

  # `ref ButtonBule` 与 `ButtonBule` 逐字节相同（sha256 3bf98ba1a9），是真正的副本；
  # `ref VbarBG`/`ref VbarFill` 不是 —— 它们是拉伸过的切片，只能当本地层。
  downs 12 10 'ref ButtonBule' ButtonBule
  add layer.moveTo   "$(into 11 12)"
  add layer.setProps '{"layer":"ButtonTxt copy","name":"ButtonTxt@down"}'
  add layer.setProps '{"layer":"ButtonTxt@down","visible":false}'
  add layer.setProps "$(name 10 ButtonBule@up)"
  add layer.setProps "$(name 11 'ButtonTxt@up#slot=title')"
  add layer.setProps "$(name 12 'BlueBt 副本#btn')"

  # 滚动视图
  add layer.setProps "$(name 14 Panel)"
  add layer.setProps "$(name 15 'VbarBG 副本')"
  add layer.setProps "$(name 16 'VbarFill 副本')"
  add layer.setProps "$(name 17 Title)"
  add layer.setProps "$(name 18 'ScrollView#scroll')"

  # 滑条
  add layer.setProps "$(name 19 Background)"
  add layer.setProps "$(name 20 Fill)"
  add layer.setProps "$(name 21 Title)"
  add layer.setProps "$(name 22 'Slider#slider')"

  # 勾选
  add layer.setProps "$(name 30 Background)"
  add layer.setProps "$(name 31 Mark)"
  add layer.setProps "$(name 32 Label)"
  add layer.setProps "$(name 33 'Toggle#toggle')"

  # 输入框
  add layer.setProps "$(name 34 Background)"
  add layer.setProps "$(name 35 Placeholder)"
  add layer.setProps "$(name 36 Label)"
  add layer.setProps "$(name 37 'InputField#input')"

  # 下拉框与它的两项
  add layer.setProps "$(name 41 Panel)"
  add layer.setProps "$(name 42 'VbarBG 副本')"
  add layer.setProps "$(name 43 VbarFill)"
  add layer.setProps "$(name 44 'DropdownList#scroll')"
  add layer.setProps "$(name 45 Background)"
  add layer.setProps "$(name 46 Mark)"
  add layer.setProps "$(name 47 Label)"
  add layer.setProps "$(name 48 'DropdownItem#toggle')"
  add layer.setProps "$(name 38 Background)"
  add layer.setProps "$(name 39 Label)"
  add layer.setProps "$(name 40 Arrow)"
  add layer.setProps "$(name 49 'Dropdown#combo')"

  # 屏里剩下的散层：只删 v1 类型后缀
  add layer.setProps "$(name 50 VbarBG)"
  add layer.setProps "$(name 2 BgColor)"
  add layer.setProps "$(name 3 CircleFilled)"
  add layer.setProps "$(name 23 Gradient)"
  add layer.setProps "$(name 24 Glow)"
  add layer.setProps "$(name 25 Bevel)"
  add layer.setProps "$(name 26 InnerGlow)"
  add layer.setProps "$(name 29 Logo)"
}

# 屏：只改名与补状态，结构不动。
CMDS=(); vocabulary
photocraft-cli run "$SRC" "${CMDS[@]}" --out "$TMP/screen.psd"

# 库：同一段改名之上，把 Buttons 里的三颗按钮搬到顶层（不复制 —— 副本留在屏里就够了），
# 再删掉非控件的顶层图层。
#
# 下拉框的两项（DropdownList/DropdownItem）**不搬**：它们是下拉框的一部分，搬出去
# 下拉框组件里就没有列表了，产物里点开是空的；而两份一模一样又会让 kit 里出现重复
# 组件。它们留在 Dropdown#combo 内部，屏里的副本被父实例吃掉，渲染才完整。
CMDS=(); vocabulary
add layer.moveTo "$(lift 6)"
add layer.moveTo "$(lift 9)"
for id in 13 51 2 3 23 24 25 26 27 28 29; do
  add layer.delete "{\"layer\":$id}"
done
photocraft-cli run "$SRC" "${CMDS[@]}" --out "$TMP/kit.psd"

mv "$TMP/screen.psd" "$SCREEN"
mv "$TMP/kit.psd" "$KIT"
echo "写出：$SCREEN"
echo "写出：$KIT"
