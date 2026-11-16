#!/usr/bin/env bash
# 把官方 psd2fgui 的 test.psd 改造成符合 docs/psd-spec.md 的界面 PSD。
#
# 源文件用旧 v1 TAG 体系（`X @up` / `X @title` 后缀、按钮不带角色标记），
# uiir 链不认这些语义，导出会退化成一堆散图。本脚本只做两件事：
#
#   1. 把 uiir 无法表达的图层形态转成它能表达的形态（智能对象→像素；
#      图层样式清掉——旧管线与官方例子导出时本来也不绘制它），像素内容不变；
#   2. 按 docs/psd-spec.md 第 3 节给图层改名（角色标记 #btn/#toggle/#slider、
#      槽位 #slot=title、状态 @up/@down、删掉 v1 后缀）。
#
# 不碰画布、位置、层级顺序与像素。
#
# 用法：scripts/irify_legacy_test_psd.sh [源.psd] [目标.psd]
set -euo pipefail

SRC="${1:-../psd2ui/.bak/psd2fgui-master/test/test.psd}"
OUT="${2:-art/screens/psd2fgui-test.psd}"
cd "$(dirname "$0")/.."

[ -f "$SRC" ] || { echo "找不到源 PSD: $SRC" >&2; exit 2; }
mkdir -p "$(dirname "$OUT")"

# 图层 id 取自源文件的图层树（photocraft-cli info），源文件不变则 id 不变。
rename() { printf '{"layer":%s,"name":"%s"}\n' "$1" "$2"; }

photocraft-cli run "$SRC" \
  --cmd layer.layerStyle.clear    --params '{"layer":45}' \
  --cmd layer.layerStyle.clear    --params '{"layer":40}' \
  --cmd layer.layerStyle.clear    --params '{"layer":41}' \
  --cmd layer.layerStyle.clear    --params '{"layer":42}' \
  --cmd layer.layerStyle.clear    --params '{"layer":43}' \
  --cmd layer.rasterize.smartObject  --params '{"layer":19}' \
  --cmd layer.rasterize.smartObject  --params '{"layer":23}' \
  --cmd layer.rasterize.smartObject  --params '{"layer":27}' \
  --cmd layer.rasterize.smartObject  --params '{"layer":34}' \
  --cmd layer.rasterize.smartObject  --params '{"layer":37}' \
  --cmd layer.setProps --params "$(rename 5  '背景')" \
  --cmd layer.setProps --params "$(rename 3  '四个文字排版')" \
  --cmd layer.setProps --params "$(rename 8  '圆角矩形@up')" \
  --cmd layer.setProps --params "$(rename 11 '圆角矩形@up')" \
  --cmd layer.setProps --params "$(rename 14 '圆角矩形@up')" \
  --cmd layer.setProps --params "$(rename 9  '客服中心#slot=title')" \
  --cmd layer.setProps --params "$(rename 12 '恢复默认#slot=title')" \
  --cmd layer.setProps --params "$(rename 15 '退出到服务器选择#slot=title')" \
  --cmd layer.setProps --params "$(rename 10 'Button_Big#btn')" \
  --cmd layer.setProps --params "$(rename 13 'Button_Big#btn')" \
  --cmd layer.setProps --params "$(rename 16 'Button_Big_1#btn')" \
  --cmd layer.setProps --params "$(rename 19 '矩形 14@up')" \
  --cmd layer.setProps --params "$(rename 23 '矩形 14@up')" \
  --cmd layer.setProps --params "$(rename 27 '矩形 14@up')" \
  --cmd layer.setProps --params "$(rename 17 '矩形 14 副本@down')" \
  --cmd layer.setProps --params "$(rename 22 '矩形 14 副本@down')" \
  --cmd layer.setProps --params "$(rename 26 '矩形 14 副本@down')" \
  --cmd layer.setProps --params "$(rename 20 '高画质#slot=title')" \
  --cmd layer.setProps --params "$(rename 24 '流畅#slot=title')" \
  --cmd layer.setProps --params "$(rename 28 '标准#slot=title')" \
  --cmd layer.setProps --params "$(rename 21 'RadioButton_Small#btn')" \
  --cmd layer.setProps --params "$(rename 25 'RadioButton_Small#btn')" \
  --cmd layer.setProps --params "$(rename 29 'RadioButton_Small#btn')" \
  --cmd layer.setProps --params "$(rename 30 '椭圆 1 副本 37')" \
  --cmd layer.setProps --params "$(rename 31 '图层 143 副本@down')" \
  --cmd layer.setProps --params "$(rename 32 'CheckButton#toggle')" \
  --cmd layer.setProps --params "$(rename 34 '轨道')" \
  --cmd layer.setProps --params "$(rename 37 '轨道')" \
  --cmd layer.setProps --params "$(rename 35 '滑块')" \
  --cmd layer.setProps --params "$(rename 38 '滑块')" \
  --cmd layer.setProps --params "$(rename 36 'Com_Slider#slider')" \
  --cmd layer.setProps --params "$(rename 39 'Com_Slider#slider')" \
  --cmd layer.setProps --params "$(rename 46 'Button_Close#btn')" \
  --cmd layer.setProps --params "$(rename 45 'x Copy@up')" \
  --out "$OUT"

echo "写出：$OUT"
