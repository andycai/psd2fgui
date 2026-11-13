# 项目字体目录

把 PSD 里用到的字体文件放进这个目录，解析阶段会优先从这里取，**优先级高于系统字体**。
文件放进来了就不需要改代码，也不需要改 `ui_project.json`。

## 放什么

PSD 里出现的每一个字体族都要有一份对应文件，扩展名限于
`.ttf` `.otf` `.ttc` `.otc` `.dfont`。

## 文件名怎么写都能被认出

解析阶段同时按两种写法建索引，所以下面三种都能命中同一个字体族：

| 放的文件 | 能被这些图层请求命中 |
| --- | --- |
| `SourceHanSansCN-Medium.otf`（PostScript 名，PSD 里存的就是这个） | `SourceHanSansCN-Medium`、`Source Han Sans CN` |
| `SourceHanSansCN-Regular.otf` | 同上（同一族的不同字重） |
| `Impact.ttf`（已经是族名） | `Impact` |

规则是：文件名先按**族名**理解（去掉 `-Bold` / `_Regular` 这类字重后缀、把驼峰拆成空格），
再按**原始文件名**理解，两种键都登记。所以：

- 一个族有多个字重时，可以只放一份，也可以放多份；同族多份时按文件名的字典序取第一个，
  结果确定可复现。
- 不要靠改文件名去"制造"一个不存在的字体——产物里的字体名取自 PSD 记录的族名，不是文件名。

## 缺字体会怎样

没找到时按 `psd2ui/parse/fonts.py` 的 `FALLBACK_FONTS` 替换，替换记录写进
`01-parse/stage.json` 的 `missing_fonts` 与 `05-ugui` / `06-fgui` 报告的告警里，
不会静默通过。

**注意**：默认兜底是 `Helvetica`，它没有中文字形。只要 PSD 里的中文文本命中了兜底字体，
产物里的中文就是方框。交付前请确认报告的 `missing_fonts` 为空。

## 字体授权

字体文件随仓库分发涉及授权，放进来之前请确认许可允许随工程分发。
