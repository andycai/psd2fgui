# PSD → FairyGUI 工程规范 v1.0

> 适用范围：大型游戏项目，UI 界面数量 100+、模块 20+、参与美术 5 人以上、需要长期迭代与增量同步。
> 目标：**PSD 是唯一视觉真源（Single Source of Truth），FairyGUI 工程是生成物**，所有映射由命名约定 + 转换工具自动完成，杜绝手工搬砖。

---

## 0. 总原则（先看这 8 条）

| # | 原则 | 说明 |
|---|---|---|
| P1 | **单向数据流** | PSD → 导出器 → FGUI 工程 → 运行时。禁止在 FGUI 编辑器里手工改结构（只可调参、挂逻辑、做动画）。下次 PSD 导入会覆盖手工改动。 |
| P2 | **约定优于配置** | 90% 的信息通过**图层名 TAG** 表达，10% 通过 PSD 同名的 `.meta.json` 表达。不做可视化拖拽配置界面。 |
| P3 | **多级复用** | 三级复用体系：界面内子组件 → 包内共享（`_Shared`）→ 全局通用（`Common` 包）。判定规则见第 10 章。 |
| P4 | **零重复像素** | 同一张图在整个工程里只允许存在一份。跨包重复由导出器 hash 检测并强制改为引用。 |
| P5 | **命名即契约** | 图层名、组件名、图片名全部是程序可读的稳定 ID，改名 = 破坏性变更，需要走变更流程。 |
| P6 | **结构归 PSD，逻辑归 FGUI** | PSD 只负责"长什么样 + 谁是谁"；控制器、关联、动画、扩展类在 FGUI 里补（且这些补充要能被增量同步保留）。 |
| P7 | **不信任人工** | 所有规则由 Lint 工具在导出前强校验，不合规直接失败，不允许"先导入后面再改"。 |
| P8 | **按需加载** | 包 = 加载单元。包的划分直接决定内存与加载时长，划分标准见 3.1。 |

---

## 1. 术语表

| 术语 | 含义 |
|---|---|
| **包（Package）** | FairyGUI 的资源包，工程目录下一个文件夹，也是运行时 `UIPackage` 的加载单元。包名是资源 URL 前缀。 |
| **组件（Component）** | 包内的 `GComponent`，可实例化、可嵌套、可被其他包引用。 |
| **元件 / 元素** | 组件内的叶子对象（图片、文本、图形、装载器…），有 `name`，供代码 `GetChild("xxx")` 访问。 |
| **控制器（Controller）** | 组件内的状态机，页面（Page）切换驱动显示列表 / 属性变化。 |
| **关联（Relation）** | 父子或兄弟间的自适应约束（居中、贴边、撑满）。 |
| **窗口（Window）** | 逻辑概念，本文约定：`Wnd*` 前缀组件 = 窗口，运行时由 `Window` 子类承载。 |
| **导出（Exported）** | FGUI 中资源/组件的"允许被其他包引用"开关。**跨包引用必须打开**。 |
| **九宫格（Scale9）** | 图片拉伸时四角不变形。FairyGUI 中对应 `scale9Grid`。 |
| **模块 PSD** | 一个功能模块对应的一张 PSD，如 `Shop.psd`。 |
| **通用 PSD** | `Common.psd`，全项目唯一的通用组件来源。 |
| **REF** | 引用标记，表示"此处不画，直接引用别处的组件/图片"。 |

---

## 2. 工程与目录结构

### 2.1 目录总览

```
project/
├─ art/                          # 美术源文件（真源，进版本库，只有美术可写）
│  ├─ psd/
│  │  ├─ Common.psd              # 通用组件包（唯一）
│  │  ├─ Common.meta.json
│  │  ├─ SharedUI.psd            # 跨模块业务共享（可选，见 3.1）
│  │  ├─ Main.psd                # 主城/主界面
│  │  ├─ Shop.psd                # 商城模块
│  │  ├─ Shop.meta.json
│  │  ├─ Bag.psd                 # 背包模块
│  │  └─ BattleHud.psd
│  └─ raw/                       # 不参与转换的原始素材（立绘、原画、切图底稿）
│
├─ tools/psd2fgui/               # 转换工具链（导出器 + Lint + 增量同步）
│  ├─ lint.py
│  ├─ export.py
│  └─ rules/
│     ├─ naming.yaml             # TAG 字典（可配置，改这里不改代码）
│     ├─ packages.yaml           # 包清单与依赖白名单
│     └─ atlas.yaml              # 图集与压缩配置
│
├─ build/ui_assets/              # 中间产物（**不进版本库**，可随时重建）
│  ├─ Common/
│  │  ├─ images/BtnPrimary__bg_up.png
│  │  └─ manifest.json           # 每张图的 hash、来源 PSD 路径、图层路径
│  └─ Shop/
│
└─ fgui/                         # FairyGUI 工程（进版本库）
   ├─ UIProject.fairy
   └─ assets/
      ├─ Common/                 # Package: Common
      │  ├─ package.xml
      │  └─ BtnPrimary/          # 组件目录（源码模式）
      ├─ Shop/
      └─ Bag/
```

### 2.2 三条铁律

1. `build/ui_assets/` 是**可丢弃的中间产物**，任何情况下不允许手工编辑它。
2. `fgui/` 里由导出器写入的部分（结构、图片、基础属性）不允许手工改；**允许手工改的只有**：控制器联动（超出 TAG 表达的部分）、关联（Relation）、Transition 动画、自定义属性（`customData`）、扩展类绑定。且这些改动记录在组件的 `customData.notes` 里，供增量同步时保留。
3. 所有手工补充必须**可脚本化复现**。如果某个补充无法用脚本复现，说明它应该写进 PSD 的 TAG，而不是手改。

### 2.3 `.meta.json`（每张 PSD 一份，与 PSD 同名同目录）

```jsonc
{
  "psd": "Shop.psd",
  "package": "Shop",            // 目标包名，必须唯一
  "packageId": "shop",          // FGUI 包 ID（小写，一旦发布不可改）
  "designResolution": [1920, 1080],
  "sourceScale": 1,             // 1=按设计分辨率出图；2=2x 出图（配合 FGUI content scale）
  "loadPolicy": "ondemand",     // ondemand | resident（常驻）
  "depends": ["Common"],        // 允许引用的包白名单，Lint 强校验
  "atlas": { "size": 2048, "groups": ["default"] },
  "safeArea": [90, 60, 90, 60],// 左/上/右/下 安全边距（刘海、圆角、手柄）
  "shared": {                   // 包内共享组件/图片的显式声明（可选，工具也会自动识别）
    "components": ["CompPriceTag"],
    "images": ["imgCoin"]
  },
  "version": 12,                // 每次结构变更 +1，用于增量同步判断
  "changelog": "1.12 新增优惠券入口"
}
```

> **约定**：`.meta.json` 缺失时，工具按默认规则推导（包名 = 文件名，`dependent = ["Common"]`），但 Lint 会输出警告。正式进版本库前必须补齐。

---

## 3. 包（Package）管理规范

### 3.1 包分类

| 类型 | 命名 | 数量 | 加载策略 | 内容 |
|---|---|---|---|---|
| **通用组件包** | `Common` | 1（唯一） | 常驻 | 按钮、页签、进度条、通用底板、空状态、通用图标、通用弹窗框 |
| **通用业务包**（可选） | `SharedUI` | 0~1 | 常驻/预加载 | 被 ≥3 个模块使用的**业务型**组件：货币条、玩家信息头、通用道具格子、红点 |
| **模块包** | 模块名 PascalCase：`Shop`/`Bag`/`BattleHud`/`Guild` | 20~40 | 按需 | 一个模块的全部界面 + 包内共享 |
| **纯资源包** | `Icon`/`Avatar`/`ItemIcon` | 0~3 | 按需 / 运行时动态 | 只有图片没有组件，供 `Loader` 运行时按 URL 加载 |
| **调试/编辑器包** | `DebugUI` | 0~1 | 仅开发包 | 不参与出包，`stripOnRelease: true` |

**粒度判定标准（分包的三条硬指标）**：

- 一个包 = 一次 `UIPackage.AddPackage`，**预估包内图片总量 ≤ 2 张 2048² 图集**；超了说明该拆。
- 一个包应在**同一时刻被整体使用**（打开商城 → 加载 Shop 包，退出 → 可整体卸载）。若某界面总是单独出现，考虑独立成包。
- **依赖方向只能向下**：`模块包 → SharedUI → Common`，禁止反向依赖，禁止模块包之间互相依赖（见 3.2）。

### 3.2 依赖规则（强约束）

```
✅ 允许：
   Common          ← 无依赖（必须是根）
   SharedUI        → Common
   Shop            → Common, SharedUI
   BattleHud       → Common, SharedUI

❌ 禁止：
   Shop → Bag          （模块之间横向依赖）
   Common → Shop       （反向依赖 / 循环依赖）
   Shop → Common → Shop（循环）
```

**如果 A 模块确实用到 B 模块的某个界面级组件**，正确处理方式是：
把该组件**下沉** —— 先移到 A、B 同级的 `SharedUI`，再让两边 REF。绝不允许直接跨模块引用，否则卸载 A 时可能出现 B 的组件被部分卸载的悬空引用。

### 3.3 PSD → 包的映射总表

| PSD | 目标包 | 顶层图层组 → | 说明 |
|---|---|---|---|
| `Common.psd` | `Common` | 每个顶层可见组 = 1 个通用组件 | 组内不允许再出现界面级结构 |
| `SharedUI.psd` | `SharedUI` | 每个顶层可见组 = 1 个共享业务组件 | 需注明被哪些模块使用 |
| `Shop.psd` | `Shop` | 每个顶层可见组 = 1 个界面（`Wnd*`）或共享组件（`_Shared` 组内） | 一 PSD 多界面 |
| `Bag.psd` | `Bag` | 同上 | |
| `Icon.psd` | `Icon` | 顶层 = 图集分组，图层 = 图标 | 无组件，纯资源 |

**映射推导规则**（工具自动执行）：
1. 包名 = `.meta.json.package`，缺省时 = PSD 文件名（去扩展名）。
2. PSD 内**顶层可见图层组** → 组件（Component），组名即组件名。
3. PSD 内**顶层可见非组图层** → 归入包级资源池（视为包内共享图片），命名 `<图层名>`，不生成组件。
4. 名为 `_Shared` 的顶层组 → **不生成组件**，其下的每个子组生成"包内共享组件"，子图层生成"包内共享图片"。
5. 名为 `__` 开头 / 隐藏的顶层组 → 忽略（参考区）。

### 3.4 包 ID 与引用方式

- 包 ID（如 `shop`）在 `.meta.json` 中显式声明，**首次发布后禁止修改**（会打断所有 `ui://` 链接与代码常量）。
- 代码里**一律按名字取**：
  ```csharp
  GObject obj = UIPackage.CreateObject("Shop", "WndShopMain");   // ✅
  GObject obj = UIPackage.CreateObjectByURL("ui://shop/wndmain"); // ❌ 禁止硬编码
  ```
- 所有可被外部引用的资源（组件、图片）在源包中必须勾选 **Exported**。导出器对 `Common` / `SharedUI` 包**默认全部勾选 Exported**（第 8 章）。

### 3.5 包的生命周期

| 策略 | 包 | 加载时机 | 卸载时机 |
|---|---|---|---|
| resident | `Common`、`SharedUI`、`Main`、`Hud` | 登录成功即加载 | 不卸载 |
| ondemand | `Shop`、`Bag`、`Guild`… | 打开模块时 | 关闭模块后延时 60s 空闲卸载，或内存告警时 LRU 卸载 |
| runtime | `ItemIcon`、`Avatar` | 首次用到时按图集分页加载 | 按图集 LRU |

> Lint 校验：任何 `ondemand` 包若被 `resident` 包 REF，Lint 报错（会造成常驻包依赖可卸载包，形成悬空）。

---

## 4. PSD 文件级规范

### 4.1 一张 PSD = 一个模块

- 一个功能模块系统的**全部界面**放在同一张 PSD 的不同顶层组里。这样便于模块整体评审、整体导出、整体卸载。
- 若单张 PSD 超过 **2000 图层** 或 **文件 > 800MB**，拆成 `Shop.psd` + `Shop_Popups.psd`，但在 `.meta.json` 中声明 `package: Shop`（两个 PSD 写入同一个包，工具按组名合并）。

### 4.2 文件命名

```
Common.psd          ✅ PascalCase，与包名一致
Shop.psd            ✅
shop_v2_final.psd   ❌ 禁止版本号/后缀（版本由 git 管）
商城.psd            ❌ 禁止中文文件名
```

### 4.3 画布规范

| 项 | 约定 |
|---|---|
| 画布尺寸 | **必须等于设计分辨率**（默认 1920×1080 横屏 / 1080×1920 竖屏），Lint 强校验 |
| 分辨率 | 72 ppi（Photoshop 的 ppi 只影响打印，工具以像素为准） |
| 颜色模式 | RGB 8bit |
| 背景 | 顶层必须有一个名为 `__canvas` 的隐藏纯色层（仅用于视觉参考，不导出，不计算进包围盒） |
| 安全区 | 关键交互元素（关闭按钮、返回、主 CTA）必须位于安全区内，`.meta.json.safeArea` 定义尺寸，Lint 检查越界 |

### 4.4 顶层结构模板

```
Shop.psd
├─ 👁‍🗨 __meta          （隐藏组）元信息/变更记录/对接人，工具忽略
├─ 👁‍🗨 __canvas        （隐藏层）画布底色，工具忽略
├─ 👁 WndShopMain      → Component: Shop.WndShopMain（窗口）
├─ 👁 WndShopBuy       → Component: Shop.WndShopBuy（窗口）
├─ 👁 PopShopLimit     → Component: Shop.PopShopLimit（弹窗）
├─ 👁 PnlShopBanner    → Component: Shop.PnlShopBanner（嵌入面板）
└─ 👁 _Shared          → 包内共享区（不生成组件）
   ├─ 👁 CompPriceTag  → Component: Shop.CompPriceTag
   └─ 👁 imgCoin       → 包内共享图片
```

### 4.5 界面组的前缀体系（顶层组命名）

| 前缀 | 语义 | 生成物 | 代码侧 |
|---|---|---|---|
| `Wnd*` | 全屏/半屏窗口 | Component | 自动生成 `WndShopMain` 窗口类骨架 |
| `Pop*` | 弹窗（模态、有遮罩） | Component + 自动 `MASK` 半透明底 | 弹窗基类 |
| `Pnl*` | 面板（嵌入其他界面） | Component | 普通组件 |
| `Item*`/`Cell*` | 列表项 | Component（设为 item 模板） | 由 List 的 itemRenderer 使用 |
| `Tip*` | 悬浮提示 | Component | |
| `Comp*` | 通用/共享复合组件 | Component | |
| `_Shared` | 共享区（保留字，不生成组件） | - | |
| `__*` | 参考区（保留字，忽略） | - | |

### 4.6 隐藏层与参考层

| 情形 | 规则 |
|---|---|
| 图层隐藏（👁 关闭） | **默认不导出、不生成元件** |
| 需要"隐藏但导出" | 图层名加 `KEEP`（如 `bg KEEP`）；仅允许用于运行时代码控制显隐的初始隐藏状态 |
| 纯参考（尺寸标注、说明文字） | 放在 `__meta` / `__canvas` 组内，或图层名加 `GUIDE` |
| 废弃但不想删 | 图层名加 `DEPRECATED`，工具跳过并输出提醒（便于清理） |

---

## 5. 图层命名语法（核心）

### 5.1 语法总式

```
<name> [TAG] [TAG=value] [TAG=a,b,c] … [//注释]
```

- `name`：**必填**，标识符。组件/顶层组用 PascalCase（`BtnPrimary`），元素用 camelCase（`btnClose`）。只允许 `A-Za-z0-9`。
- `TAG`：**全大写**，空格分隔，顺序无要求。
- `//` 之后为注释，工具完全忽略，可写中文。
- **字符集铁律**：Photoshop 图层名**不允许** `/`、`\`、`:`、`*`、`?`、`"`、`<`、`>`、`|`。因此本规范统一用 **`.`** 分隔包与组件（`Common.BtnPrimary`），用 `=` 传值，用 `,` 分隔多值。
- 单个图层名长度 ≤ 255 字符；建议 ≤ 60。

**示例**：
```
btnBuy BUTTON //购买按钮
bg IMG 9S=20,20,20,20 JPG
title TXT SIZE=36 COLOR=#FFD700 FONT=title BOLD
iconItem LOADER URL=item //运行时按道具 id 换图
btnClose REF=Common.BtnClose
hpBar PROGRESS REVERSE
maskTop MASK
```

### 5.2 类型 TAG（决定生成什么对象）

| TAG | 生成物 | 默认行为 |
|---|---|---|
| `IMG` | `GImage` | 导出为该图层区域的 PNG |
| `TXT` | `GTextField` / `GRichTextField` | 不导出图片；取 PSD 文本内容、字号、颜色、对齐 |
| `RICH` | `GRichTextField` | 支持 UBB/HTML 子集 |
| `GRAPH` | `GGraph` | **不导出图片**，纯色矩形/圆形，零图集开销 |
| `LOADER` | `GLoader` | 不导出图片；空白占位，运行时填 URL |
| `MOVIEECLIP` / `MC` | `GMovieClip` | 帧序列图（见 5.6） |
| `BUTTON` | 按钮组件 | 见第 7 章，强制组件化 |
| `PROGRESS` | `GProgressBar` | 见 7.4 |
| `SLIDER` | `GSlider` | 见 7.4 |
| `SCROLL` | 启用 ScrollPane 的组件 | 见 7.4 |
| `LIST` | `GList` | 见 7.3，组内 item 自动成为 item 组件 |
| `TREE` | `GTree` | 同 LIST，`LEVEL=n` 定义层级 |
| `COMBOBOX` | `GComboBox` | 下拉框 |
| `COMP` | 强制生成独立组件（可复用） | 覆盖默认内联行为 |
| `INLINE` | 强制内联展开为图层 | 覆盖默认组件化行为 |
| `REF` | 引用外部组件/图片 | 见第 9 章，**不导出任何图片** |
| `MASK` | 遮罩 | 同组内位于其之前的内容被它裁剪 |
| `WINDOW` | 窗口标记（通常 `Wnd*` 已暗示） | 生成 Window 骨架 |
| `GUIDE` | 参考层，忽略 | |
| `DEPRECATED` | 忽略 + 提醒 | |
| `KEEP` | 隐藏层也导出 | |

### 5.3 属性 TAG

| TAG | 适用 | 值 | 说明 |
|---|---|---|---|
| `9S=l,t,r,b` | IMG | 像素 | 九宫格，`9S=20` 等价四边相同。**自动关闭 Trim** |
| `TILE` | IMG | - | 平铺，同样关闭 Trim |
| `NOTRIM` | IMG | - | 不裁切透明边（需要保持对位时用，如特效定位） |
| `QUALITY=n` | IMG | 1~100 | JPG 质量；默认 80 |
| `JPG` | IMG | - | 强制 JPG（无透明通道的大图） |
| `PNG8` | IMG | - | 强制 PNG8（图标类，配合色板） |
| `SINGLE` | IMG | - | 不进图集，单独散图（大图/立绘/加载即用） |
| `ATLAS=name` | IMG | 图集名 | 指定进哪个图集 |
| `SIZE=w,h` | 组 | 像素 | **强制组件尺寸**（组内无可像素化内容时必填；List item 必填） |
| `ALPHA=n` | IMG/组 | 0~100 | 半透明；PSD 图层不透明度会被自动读取，此 TAG 用于显式声明 |
| `COLOR=#RRGGBB` | TXT/GRAPH | 十六进制 | 文本颜色 / 图形填充色 |
| `SIZE=n`（对 TXT） | TXT | 磅/像素 | 字号 |
| `FONT=key` | TXT | 字体 key | 映射到项目字体表（见第 12 章），禁止直接写字体全名 |
| `BOLD` / `ITALIC` | TXT | - | 粗体/斜体 |
| `ALIGN=l/c/r` | TXT | - | 水平对齐；`VALIGN=t/m/b` 垂直对齐 |
| `STROKE=n,#color` | TXT | - | 描边 |
| `SHADOW=x,y,#color` | TXT | - | 阴影 |
| `SINGLELINE` / `MULTILINE` / `WORDWRAP` | TXT | - | 单行/多行/自动换行 |
| `I18N=key` | TXT | key | 多语言 key，运行时替换；PSD 中文字作为默认中文文案 |
| `MAXLEN=n` | TXT（输入） | - | 输入文本最大长度 |
| `URL=str` | LOADER | - | 默认 URL 或占位符，如 `URL=item/{id}` |
| `CORNER=n` | GRAPH | 像素 | 圆角（>0 时降级为九宫格图片，因 GGraph 圆角支持有限） |
| `SHAPE=rect/circle` | GRAPH | - | 形状，默认 rect |
| `PIVOT=x,y` | 任意 | 0~1 | 轴心，默认 `0,0`（左上）。**强烈建议保持默认** |
| `TOUCH` / `NOTOUCH` | 任意 | - | 是否可点击（默认：图片不可点，按钮可点） |
| `GRAY` | 任意 | - | 初始置灰 |
| `VISIBLE=false` | 任意 | - | 初始隐藏（等价隐藏层 + `KEEP`） |
| `NAME=xxx` | 任意 | - | 覆盖图层名为元件名（用于 PSD 图层名需要写中文注释时） |
| `DATA=key:val` | 任意 | - | 写入 `customData`，供逻辑层读取 |

### 5.4 状态 TAG（多态组件的核心）

用 `@` 前缀标记"该图层只在某状态下显示"：

| TAG | 语义 | 适用组件 |
|---|---|---|
| `@up` | 常态 | 按钮、页签 |
| `@down` | 按下 | 按钮 |
| `@over` | 悬停（PC） | 按钮 |
| `@selected` | 选中 | 按钮、页签、复选框 |
| `@disabled` | 禁用 | 按钮、页签、进度条 |

**组合示例**：
```
bg@up        IMG 9S=20      // 默认态底板
bg@down      IMG 9S=20      // 按下态
bg@disabled  IMG 9S=20      // 禁用态
label@disabled TXT COLOR=#888888
```

**生成规则（见 7.2 详表）**：工具把同一 `name` 前缀的所有 `@state` 图层合并成一个对象，用控制器切换。

### 5.5 布局 / 适配 TAG

| TAG | 说明 |
|---|---|
| `FULLSCREEN` | 撑满父容器（宽高关联），背景底板常用 |
| `CENTER` | 水平垂直居中 |
| `CENTERX` / `CENTERY` | 单轴居中 |
| `DOCK=l,t,r,b` | 贴边（如 `DOCK=r,t` 右上贴边） |
| `FIXED` | 不随父容器缩放（作为锚定子节点） |
| `NOSCALE` | 不参与 FGUI 的全局内容缩放（用于需要像素精确的元素，如扫描线、1px 分割线） |

> 这些 TAG 生成 FairyGUI 的 **Relation**。设计师只需标注，具体参数（是否保持比例）由 `rules/naming.yaml` 统一配置。

### 5.6 序列帧 TAG

```
effFire MC FPS=24 LOOP   // 组内每个子图层 = 一帧，按图层顺序（最上为第 0 帧）
```
生成 `GMovieClip`。

---

## 6. 图层树 → 组件树的转换规则

### 6.1 组件化判定（最关键的一条规则）

| 图层 | 默认行为 |
|---|---|
| **顶层可见组** | → **生成组件**（Component） |
| **嵌套组（组内组）** | → **默认内联**（展开为父组件的普通子对象，不生成组件），**除非** 带 `COMP` / `BUTTON` / `LIST` / `PROGRESS` / `SLIDER` / `SCROLL` / `COMBOBOX` TAG |
| 顶层可见非组图层 | → 包级共享图片 |
| 组内非组图层 | → 元件（GImage/GTextField/…） |
| `_Shared` 组下的子组 | → **生成组件**（包级共享） |
| 带 `INLINE` 的组 | → 强制内联 |

**为什么默认内联？** 避免"每个视觉分组都变成一个组件"导致的组件爆炸（一个大项目上千组件无法维护）。只有**明确需要复用、需要代码整体操作、需要成为列表项**的分组才组件化。

### 6.2 元素默认映射（无 TAG 时）

| PSD 图层类型 | 无 TAG 时的默认处理 |
|---|---|
| 像素图层 | `IMG` |
| 文字图层 | `TXT` |
| 形状图层（纯色矩形/圆形） | `GRAPH`（若带渐变/描边/复杂效果 → 烘焙为 `IMG`） |
| 智能对象 | 展开其内部（递归）；若锁定则按位图处理为 `IMG` |
| 调整图层（曲线/色阶） | **Lint 报错**：效果必须烘焙进目标图层 |
| 图层组 | 见 6.1 |

### 6.3 位置与尺寸计算

1. **坐标系**：PSD 画布左上 = (0,0)；FGUI 组件左上 = (0,0)。元素坐标 = 元素包围盒左上角 **相对父组包围盒左上角** 的偏移。
2. **组件尺寸**：默认 = 组内所有可见子内容的**并集包围盒**。若组内有 `SIZE=w,h` TAG 或组是 List item，以 `SIZE` 为准（子内容可超出，超出部分作为"溢出内容"）。
3. **Trim**：导出图片默认**裁掉完全透明的边缘**，并在 FG 中通过 `x/y` 偏移还原位置。**例外**：`9S` / `TILE` / `NOTRIM` 关闭 Trim。
4. **抗锯齿半像素**：所有图层边界必须落在整数像素上，Lint 检查非整数坐标并自动 round（输出 warning 让设计师修正）。
5. **不透明度**：PSD 图层 `不透明度 < 100%` → 写入元件 `alpha`；填充 0% → 视为 `GUIDE` 忽略。
6. **图层样式**（投影/外发光/渐变叠加/描边）：**一律烘焙进导出图**（`IMG`），因为 FGUI 图片不支持这些效果。**例外**：文字图层的描边与阴影用 `STROKE` / `SHADOW` TAG 交给 FGUI 渲染（避免每个字号都生成一张图）。

### 6.4 命名与唯一性

- 组件内**元件名必须唯一**（Lint 强校验），重名自动追加 `_2` 并报错（不允许自动静默改名）。
- 图片资源名格式：`{Component}__{Element}.png`（默认）。可在 `atlas.yaml` 开启短名模式 `{Element}.png`，但需保证包内唯一。
- 元件名即代码访问键：`GetChild("btnBuy").asButton`。**改名即破坏性变更**。

---

## 7. 组件（Component）规范

### 7.1 普通组件

- 组件名 PascalCase，与 PSD 组名完全一致。
- 组件必须有明确尺寸（见 6.3）。
- 组件内第一个子对象若叫 `bg` 或带 `FULLSCREEN`，工具自动为其加宽高关联。

### 7.2 按钮组件（重点）

#### PSD 图层规范

```
BtnPrimary BUTTON                        // 组带 BUTTON → 按钮组件
├─ bg@up        IMG 9S=24,24,24,24
├─ bg@down      IMG 9S=24,24,24,24
├─ bg@over      IMG 9S=24,24,24,24      // 可选（PC 端）
├─ bg@selected  IMG 9S=24,24,24,24      // 可选
├─ bg@disabled  IMG 9S=24,24,24,24 GRAY
├─ title        TXT SIZE=28 COLOR=#FFFFFF ALIGN=c //按钮文字（固定名 title）
├─ icon         LOADER                  // 可选图标位
└─ hit          GRAPH ALPHA=0 TOUCH     // 可选：扩大点击区（alpha=0 但可点）
```

#### 状态 → 控制器映射表

| PSD 状态层 | 生成的 FGUI 结构 |
|---|---|
| `@up` / 无状态后缀 | 放入 `button` 控制器的 **up 页**（index 0） |
| `@down` | `button` 控制器的 **down 页**（index 1） |
| `@over` | `button` 控制器的 **over 页**（index 2） |
| `@selected` | 新建**自定义控制器 `selected`**（页面 `off` / `on`），作用于 `selected` 页显示列表；同时设置按钮 `selectedController` |
| `@disabled` | 新建**自定义控制器 `disabled`**（页面 `off` / `on`），页面 `on` 时额外 `grayed = true` |

**为什么 `selected` / `disabled` 不塞进 `button` 控制器？**
因为 FairyGUI 内置的 `button` 控制器是"按下/抬起/悬停"这一组**互斥的交互态**，而"选中"和"禁用"是**与按压正交的独立维度**（可以既选中又按下）。把它们拆成独立控制器，才能表达 `选中+禁用` 这类组合，且代码侧可以独立 `SetSelectedControllerIndex`。

> ⚠️ 不同 FairyGUI 版本的 `button` 控制器页数与命名略有差异（up/down/over/selectedOver）。**以你当前版本的编辑器为准**，本规范只约束 PSD 侧的写法与控制器**命名**（`button` / `selected` / `disabled`），映射表由 `rules/naming.yaml` 配置，升级 FGUI 时改配置即可。

#### 按钮组件的硬性约定

1. **文字元素固定命名为 `title`**。所有引用方统一 `btn.title = "确定"`。
2. **点击区**：按钮组件根尺寸即点击区；需要扩大时用 `hit GRAPH ALPHA=0` 撑大（不要用透明 PNG 撑，浪费图集）。
3. **九宫格**：所有按钮底板必须 `9S`，保证任意文字长度下拉伸不变形。Lint 检查：宽度 > 高度的按钮底板若无 `9S` → 报错。
4. **禁用态三选一**（按优先级）：独立灰图 `@disabled` > `GRAY`（置灰）> 无。默认推荐"独立灰图"，置灰效果在低端机上偏色。
5. 按钮组件内**禁止**放业务专属内容（如具体道具图），只能放通用结构。

### 7.3 列表与 Item

```
listGoods LIST VERTICAL GAP=8          // 组带 LIST
└─ ItemGoods SIZE=180,220              // 组内第一个组 = item 模板（自动组件化）
   ├─ bg        IMG 9S=12
   ├─ icon      LOADER URL=item
   ├─ txtName   TXT
   └─ btnBuy    REF=Common.BtnPrimary
```

| TAG | 说明 |
|---|---|
| `LIST` | 生成 `GList` |
| `VERTICAL` / `HORIZONTAL` | 布局方向 |
| `GAP=n` | 间距 |
| `VIRTUAL` | 虚拟列表（**item 数量 > 30 时必须开启**） |
| `ROWS=n` / `COLS=n` | 网格 |
| `LOOP` | 循环列表 |
| `ITEM=Pkg.Comp` | item 引用外部组件（不在本 PSD 内定义） |
| `SELMODE=single/multi/none` | 选择模式 |
| `AUTORESIZE` | item 尺寸自适应内容 |

- item 组件**必须**声明 `SIZE`（虚拟列表依赖固定尺寸计算滚动区域）。
- 每个 List 的 item 组件命名必须以 `Item` 或 `Cell` 开头，便于代码侧 `list.itemRenderer` 匹配。
- 虚拟列表下，item 内**禁止**使用 `Transition`（会与滚动冲突），改用控制器。

### 7.4 进度条 / 滑块 / 滚动容器

```
barHp PROGRESS REVERSE                  // REVERSE = 从右往左/从下往上
├─ bg     IMG 9S=8
└─ bar    IMG 9S=8                      // 命名固定：bg 为底，bar 为填充

sliderVol SLIDER HORIZONTAL
├─ bg     IMG 9S=6
├─ bar    IMG 9S=6
└─ grip   IMG                           // 命名固定：grip 为滑块

scrollContent SCROLL VERTICAL BOUNCE    // 组启用 ScrollPane
└─ content SIZE=600,1200                // 内容容器
```

**固定命名**（工具按名识别，PSD 中必须一致）：进度条 `bg` + `bar`；滑块 `bg` + `bar` + `grip`。

### 7.5 Loader 与动态资源

- 所有**运行时才会确定内容**的位置（道具图标、头像、技能图标、 Banner 广告）必须用 `LOADER`，PSD 里只画占位框。
- `URL` TAG 只写**占位语义**，不写真路径：`URL=item/{id}`、`URL=avatar`。
- Loader 尺寸必须显式（用占位框的实际尺寸），运行时 `Loader` 会按尺寸缩放。
- **禁止**把道具图标画进 PSD 当"示意图"后忘记删除 —— Lint 检查 `LOADER` 组内是否还有像素图层残留。

### 7.6 窗口（Window）

- `Wnd*` / `Pop*` 组件自动带：全屏底板 `bg`（`FULLSCREEN`）、可选模态遮罩。
- `Pop*` 自动生成一层 `MASK` 半透明黑底（`ALPHA=60`），并置于最底层，命名固定为 `modal`。
- 窗口关闭按钮约定：**必须**命名为 `btnClose`，且 `REF=Common.BtnClose`。代码侧统一定位。
- 窗口内容区边界：用 `SIZE` 或 `__bounds GUIDE` 参考层标注，工具读取安全区做适配。

---

## 8. 通用组件包 `Common` 规范

### 8.1 唯一性铁律

- **全项目只有一张 `Common.psd`**，对应**唯一一个 `Common` 包**。禁止第二张 PSD 写入 `Common` 包。
- `Common` 包的**所有组件与图片默认全部勾选 Exported**（工具自动），保证任何模块都能 REF。
- `Common` 包**不允许依赖任何其他包**（依赖必须为空）。若某个"通用"组件依赖了业务资源 → 它属于 `SharedUI`，不属于 `Common`。

### 8.2 `Common.psd` 结构

```
Common.psd (1920x1080, 但实际画布按最大组件尺寸即可)
├─ __meta
├─ BtnPrimary      BUTTON       // 主按钮（黄）
├─ BtnSecondary    BUTTON       // 次按钮（灰）
├─ BtnClose        BUTTON       // 关闭按钮（无文字）
├─ BtnTab          BUTTON       // 页签（含 @selected）
├─ BtnCheck        BUTTON       // 复选框（含 @selected）
├─ FrameWindow     COMP 9S=40   // 通用窗口底板
├─ FramePanel      COMP 9S=24   // 通用面板底板
├─ BarProgress     PROGRESS
├─ BarLoading      PROGRESS
├─ CellEmpty       COMP         // 空状态（无数据）
├─ CellRedDot      COMP         // 红点
├─ CompCurrencyBar COMP         // 货币条（结构通用，数值由代码填）
├─ IconCoin        IMG          // 通用小图标（散图，进 icons 图集）
├─ IconGem         IMG
├─ ImgDivider      IMG 9S=0,0,0,0 TILE  // 分割线
└─ ImgMaskRound    IMG 9S=16    // 通用圆角遮罩底
```

### 8.3 通用组件的准入标准（满足任一即可进 `Common`）

1. 被 **≥3 个模块** 使用，且**不含任何业务语义**（按钮、底板、进度条、红点、空状态）。
2. 是**交互原语**（按钮/输入/滚动/进度），不管当前被几个模块用，都进。
3. 是**跨模块统一的视觉规范件**（统一的弹窗框、统一的标题样式、统一的分割线）。

**不满足的**（如"货币条"、"道具格子"）放 `SharedUI`，因为带业务语义，变化频率高。

### 8.4 变更控制

- `Common` 包的组件**删除或改名**需走评审：导出器会扫描全部 PSD 的 `REF`，若存在引用则**拒绝导出**并列出引用位置。
- 允许"新增"和"加状态"（如给 `BtnPrimary` 补一个 `@disabled`），不允许"改尺寸/改结构"而不通知。
- `Common.psd` 每次发版，`.meta.json.version +1`，全量回归一次 UI 冒烟。

---

## 9. 跨模块引用规范（REF）

### 9.1 语法

```
图层名 REF=包名.组件名           // 引用组件
图层名 REF=包名.图片名           // 引用图片（较少用）
图层名 REF=包名.组件名?k=v&k2=v2 // 带初始属性覆盖
```

**示例**：
```
btnClose    REF=Common.BtnClose
btnBuy      REF=Common.BtnPrimary?title=购买
tabHot      REF=Common.BtnTab?title=热卖&selected=1
imgCoin     REF=Common.IconCoin
iconFrame   REF=Common.FramePanel?9S=16,16,16,16
```

### 9.2 占位层要求（设计师怎么画）

设计师在 PSD 里**照常画出该组件的样子**（便于视觉评审），但：

| 情形 | 写法 | 工具行为 |
|---|---|---|
| 用**矩形形状层**占位 | `btnBuy REF=Common.BtnPrimary` + 形状层 | ✅ 推荐。只读位置尺寸，**不导出图片** |
| 用**照搬的像素图**占位 | `btnBuy REF=Common.BtnPrimary MOCK` | ✅ 允许。像素内容被丢弃（视为 mock），只取位置尺寸 |
| 忘记标 REF，直接画了 | - | ❌ Lint **报错**：检测到与 `Common` 中 hash 相同的像素，必须改为 REF |

### 9.3 属性覆盖

`?k=v` 支持覆盖：
- `title`（按钮文字）
- `selected` / `disabled`（初始状态 0/1）
- `text`（非按钮组件的文本）
- `w` / `h`（**强烈建议**：REF 后显式给尺寸，因为通用组件九宫格后尺寸可变）
- `9S`（覆盖九宫格，慎用）
- `data`（写入 customData）

**约定**：覆盖只用于"初始状态"，**运行时状态一律由代码设置**。PSD 里写 `?title=购买` 只是为了视觉评审时看到正确文案。

### 9.4 引用的禁区

| 禁止 | 原因 |
|---|---|
| REF 一个未勾选 Exported 的资源 | FGUI 跨包引用失效 |
| 模块 A REF 模块 B 的组件 | 违反依赖方向，见 3.2 |
| 在 REF 层下面再画子图层 | 引用是原子的，不能往里加内容；需要扩展 → 在 Common 里加参数化状态 |
| 把通用组件的像素**复制粘贴**到业务 PSD 里改颜色 | 破坏复用；正确做法是在 Common 里新增一个变体组件（如 `BtnPrimaryRed`） |

### 9.5 通用组件需要"业务变体"时的处理

优先级：
1. **参数化**：通用组件暴露 `title` / `icon` / `color` 等可覆盖属性（推荐）。
2. **加控制器页**：在 Common 组件里加一个控制器（如 `style`，页 `yellow` / `red`），业务侧 REF 时指定 `?style=red`。
3. **派生组件**：`Common` 里新建 `BtnDanger`，内部 REF `BtnPrimary?style=red`（Common 包内部允许自引用）。
4. **最后手段**：业务包内新建组件，内部 REF Common 组件 + 叠加自己的内容（允许，但要注明）。

---

## 10. 复用与去重规则（三级复用体系）

### 10.1 三级层次

| 层级 | 位置 | 适用范围 | 生成物 | 谁来定 |
|---|---|---|---|---|
| **L1 界面内子组件** | 界面组内的嵌套组（带 `COMP`） | 仅该界面内部复用 | 组件（不 Exported） | 设计师自行判断 |
| **L2 包内共享** | `_Shared` 组 | 同一模块内 ≥2 个界面使用 | 组件/图片（Exported，供本包内引用） | 设计师 + 工具自动提示 |
| **L3 全局通用** | `Common.psd` / `SharedUI.psd` | 跨模块使用 | 组件/图片（Exported） | 需评审准入，见 8.3 |

### 10.2 提取判定决策树

```
某个视觉元素 E
├─ 只在一个界面的一处出现
│   └─ 保持为界面内普通图层（内联，不组件化）
├─ 在一个界面内出现 ≥2 次（结构完全相同，仅位置/文案不同）
│   └─ L1：界面内子组件（组 + COMP），两处用 REF 引用
│        REF=.CompXxx     （"." 前为空 = 同包内引用，见下方约定）
├─ 在同一 PSD 的 ≥2 个界面中出现
│   └─ L2：移到 _Shared 组，生成包内共享组件，各处 REF=Shop.CompXxx
├─ 在不同模块（不同 PSD）中出现
│   ├─ 无业务语义（按钮/底板/图标/进度条）→ L3：Common
│   └─ 有业务语义（货币条/道具格/玩家头）→ L3：SharedUI
└─ 内容运行时才确定（道具图标/头像/技能）
    └─ 不复用，用 LOADER 占位
```

> **同包内引用写法**：`REF=.CompPriceTag`（包名留空 = 当前包）。Lint 会补全为 `Shop.CompPriceTag`。

### 10.3 图片像素级去重（自动）

导出器对每张待导出图片执行：

1. Trim 透明边 → 得到像素 buffer。
2. 计算 **内容 hash**（`sha1(pixel buffer + alpha)`），忽略文件名、PSD 位置、图层名。
3. 查全局 `image_index.json`（跨所有包的图片索引）：
   - **命中且同包** → 复用同一张图，元件指向同一资源。
   - **命中但跨包** → 分两种情况：
     - 目标图在 `Common` / `SharedUI` → **自动改写为 REF**，不重复导出，并输出提示。
     - 目标图在另一个**业务包** → **不自动改写**，输出 `DUPLICATE_CROSS_PACKAGE` 警告，要求人工决策（下沉到 SharedUI / 或确实是巧合）。
   - **未命中** → 正常导出，写入索引。

4. 尺寸容差：允许 ±1px（抗锯齿差异），超过则视为不同图。

### 10.4 Lint 自动提示"建议提取"

导出器扫描同一 PSD：
- 若两组图层树的**结构签名**（子图层名序列 + 相对坐标 + 内容 hash）相同 → 提示 `SUGGEST_EXTRACT`，给出建议的组件名与放置层级。
- **不自动改写**（自动改写会让设计师失去对结构的掌控），只在报告中列出，由设计师确认后手动加 `COMP` + `REF`。

### 10.5 复用的代价（别过度抽象）

| 反模式 | 问题 |
|---|---|
| 把只有 1 处使用的东西做成组件 | 组件数量爆炸，维护成本 > 收益 |
| 为了复用把两个相似但会分化的元素合并 | 后期需求分化，改一个坏另一个 |
| 通用组件参数过多（10+ 控制器 + 一堆覆盖） | 变成"配置地狱"，不如复制两份 |
| 跨模块引用业务组件 | 卸载时出现悬空引用 |

**经验阈值**：同一结构出现 **≥2 次**才提取；差异点 **>3 处**就宁可复制。

---

## 11. 图片与图集规范

### 11.1 导出格式决策

| 内容 | 格式 | 依据 |
|---|---|---|
| 含半透明/不规则边缘（图标、按钮、道具） | PNG-24（或 PNG-8 若颜色 ≤256） | - |
| 大块背景、立绘、无透明 | JPG `QUALITY=80` | 体积 1/5 |
| 纯色矩形/圆形 | `GRAPH`，**不导出** | 零开销 |
| 需要拉伸的底板 | PNG + `9S` | 见 11.2 |
| 序列帧动画 | PNG 序列 → FGUI 动画/序列帧图集 | |
| 超大图（>1024 单边） | `SINGLE`（散图，不进图集） | 避免撑爆图集 |

### 11.2 九宫格（Scale9）与平铺（Tile）

- 所有**会被拉伸**的底板（按钮底、弹窗框、进度条、列表项底）**必须**标 `9S`。
- `9S` 值基于**导出后图片**的像素坐标。因为 `9S` / `TILE` 会**自动关闭 Trim**，所以坐标 = PSD 图层内的像素坐标，工具按 Trim 开关自动换算，设计师无需关心。
- **Lint 强校验**：
  - 宽度 > 高度且会被文字撑开的按钮底 → 无 `9S` 报错。
  - `9S` 的 left+right 必须 < 图宽，top+bottom 必须 < 图高。
  - 九宫格中心区域必须为纯色/规则渐变（有具体图案时拉伸会穿帮，Lint 无法检测，靠评审）。
- `TILE`：平铺图（分割线、纹理底），同样关闭 Trim，且要求**宽高为 2 的幂**或至少能被整除（避免平铺接缝）。

### 11.3 Trim 与 Pivot

| 规则 | 说明 |
|---|---|
| 默认 Trim | 裁掉全透明边，位置用 x/y 还原。收益：图集利用率 +15~30% |
| 关闭 Trim | `9S` / `TILE` / `NOTRIM` / 序列帧 / 需要与其他图精确对位的特效层 |
| 默认 Pivot | 左上 `0,0`。**全项目统一**，禁止用 `PIVOT=0.5,0.5` 除非是旋转/缩放动画元素 |
| 旋转图层 | Lint 报错：PSD 中有旋转的像素图层应烘焙为水平（FGUI 中旋转用元件 `rotation`，但缩放旋转会糊，建议出图即为最终角度） |

### 11.4 图集划分

```
每包默认 1 张图集：{Package}_atlas0，尺寸 2048×2048
超出 → 自动拆 {Package}_atlas1 …
```

**划分原则**（比"塞满"更重要）：

1. **同屏优先**：同时出现在屏幕上的图尽量在同一图集（减少 drawcall 切换）。工具按"界面归属"分组：同一界面的图进同一图集，跨界面共享的图进公共图集。
2. **常驻与临时分离**：`Common` 拆成 `common_ui`（按钮/图标，常驻）与 `common_bg`（大底板，可延后）。
3. **SINGLE 图不进图集**：>1024px 或标记为 `SINGLE` 的图独立散图。
4. **动态图集分离**：`Icon`/`Avatar` 等运行时按 URL 加载的资源，按 **64 或 256 张一页**分页图集，便于 LRU 卸载。
5. 单图集不允许超过 2048×2048（低端机 4096 有兼容风险）。

### 11.5 压缩与平台配置（`rules/atlas.yaml`）

```yaml
default:
  png: pngquant --quality=70-90      # 有损量化，肉眼无损
  jpg: 85
  pot: false                          # 是否补齐 2 的幂
platforms:
  android: { texture: ETC2_RGBA8, alpha: separate }
  ios:     { texture: ASTC_6x6 }
  web:     { texture: PNG, alpha: none }
  editor:  { texture: RGBA32 }
```

> 约定：美术侧只出 PNG/JPG 源，**平台压缩由构建管线处理**，PSD 与 FGUI 工程不感知。

### 11.6 效果烘焙规则（重要）

| PSD 效果 | 处理 |
|---|---|
| 投影 / 内阴影 / 外发光 | **烘焙进图**（扩展画布，把阴影范围纳入图层包围盒）。禁止留成图层样式让工具忽略 |
| 渐变叠加 | 烘焙 |
| 描边（图形） | 烘焙 |
| 描边 / 阴影（**文字**） | 不烘焙，用 `STROKE` / `SHADOW` TAG 交给 FGUI 实时渲染 |
| 混合模式（叠加/柔光/正片叠底） | 烘焙 |
| 图层不透明度 <100% | 若作用于单张图 → 写入 `alpha`；若作用于组 → 烘焙 |
| 蒙版（图层蒙版/剪贴蒙版） | 烘焙为一张带 alpha 的图，或用 `MASK` TAG 交给 FGUI（后者更省内存，优先） |

---

## 12. 文本与字体规范

### 12.1 字体映射表（`rules/fonts.yaml`）

禁止在 PSD 里直接写字体全名（`"Microsoft YaHei"`），统一用 key：

```yaml
fonts:
  title:  { fguiFont: "ui_title",  source: "SourceHanSans-Bold.ttf", bitmap: false, fallback: "body" }
  body:   { fguiFont: "ui_body",   source: "SourceHanSans-Regular.ttf", bitmap: false }
  num:    { fguiFont: "ui_num",    source: "num_0-9.png", bitmap: true }   # 数字用位图字体
  damage: { fguiFont: "ui_dmg",    source: "dmg_0-9.png", bitmap: true }   # 战斗飘字
```

- `FONT=num` 的文本框 → 生成位图字体文本（`GBitmapFont`），**性能关键**（伤害数字、倒计时、货币数量）。
- 全项目字体 key **≤ 8 个**。新增需评审（每个字体都是一份内存与图集开销）。

### 12.2 文本图层规范

```
txtName TXT FONT=body SIZE=28 COLOR=#E8DCC0 ALIGN=c VALIGN=m STROKE=2,#000000
```

| 项 | 约定 |
|---|---|
| 默认文本 | PSD 里的实际文字内容作为默认文案，进 FGUI 的 `text` |
| 多语言 | 加 `I18N=key`；**不加则视为硬编码中文**（Lint warning） |
| 字号 | 必须是偶数（避免半分辨率下模糊）；Lint warning |
| 颜色 | `COLOR=#RRGGBB`；语义色可用 `COLOR=primary`（映射到色板表 `rules/colors.yaml`） |
| 对齐 | 文本框边界 = PSD 文字图层边界，**设计师必须把文本框画准**（影响自动换行与对齐） |
| 单行/多行 | 默认按 PSD 文本是否含换行判断；显式用 `SINGLELINE` / `WORDWRAP` |
| 输入文本 | `INPUT` TAG + `MAXLEN=n` + `PROMPT=提示语` |
| 动态数字 | 用 `FONT=num`，且文本元素命名以 `num` 开头（`numPrice`） |

### 12.3 多语言策略

- **不生成多套 UI 包**（会让包数量翻倍）。统一：文本走 i18n 表运行时替换（`UIPackage.SetString` 或自建替换器）。
- **图片中的文字**（如"限时特惠"角标）：用控制器 `lang`（页 `zh` / `en` / `jp`）切换多套图，PSD 中用 `@zh` / `@en` 标记：

  ```
  tagHot@zh  IMG //限时特惠
  tagHot@en  IMG //Limited
  ```
  工具自动生成 `lang` 控制器，页面名 = 语言码。
- 阿拉伯语/希伯来语 RTL：不在 v1 范围，预留 `RTL` 标记。

---

## 13. 控制器（Controller）规范

### 13.1 来源分类

| 来源 | 命名 | 说明 |
|---|---|---|
| 工具自动生成 | `button`、`selected`、`disabled`、`lang` | 由状态 TAG 生成，工具全权管理，**禁止手工改页面顺序** |
| PSD 显式声明 | `CTRL=name` 组 + 子层 `@pageName` | 设计师定义的多态 |
| FGUI 内手工补充 | 语义名，如 `state`、`tabIndex` | UI 程序补充，需写入 preserve 清单 |

### 13.2 PSD 中显式声明控制器

```
pnlReward CTRL=quality                 // 组声明一个叫 quality 的控制器
├─ frame@white   IMG
├─ frame@green   IMG
├─ frame@blue    IMG
├─ frame@purple  IMG
└─ icon          LOADER
```
→ 生成组件 `pnlReward` + 控制器 `quality`（页面 `white/green/blue/purple`，顺序 = 图层从上到下）。

也可以用一行式：`imgIcon CTRL=quality@white`。

### 13.3 命名铁律

- **禁止出现 `c1` / `c2`** 这类默认名（自动生成除外）。所有手工控制器必须语义命名。
- 控制器名 camelCase，页面名全小写（`on`/`off`/`normal`/`vip`）。
- 一个组件的控制器 **≤ 5 个**（超出说明该组件该拆了）。
- 页面数 ≤ 8（页面过多会让美术难以预览全部状态）。

### 13.4 与代码的契约

- 控制器名与页面名**进代码常量表**（`UICtrl.Shop.Quality`），由导出器自动生成常量文件，禁止手写字符串。
- 控制器页面**顺序变更 = 破坏性变更**（代码按 index 设值时）。新增页面只能**追加**。

---

## 14. 布局与适配（Relation / 安全区）

### 14.1 适配模式（项目级统一，写进 `.meta.json`）

| 模式 | 适用 | 行为 |
|---|---|---|
| **适配高度 + 宽度扩展**（横屏推荐） | 1920×1080 横屏 MMO/SLG | 高度固定，宽度按屏幕比例向两侧延伸，背景需 `FULLSCREEN` |
| **适配宽度 + 高度扩展**（竖屏推荐） | 1080×1920 竖屏卡牌 | 宽度固定，上下延伸 |
| **固定设计分辨率 + 黑边** | 强竞技/对称玩法 | 严格等比，多余部分黑边（需美术接受） |

### 14.2 元素级适配标注

设计师只需要在 PSD 里标 `FULLSCREEN` / `CENTER` / `DOCK=r,t`，工具生成对应 Relation。

**强制要求**：

| 元素 | 要求 |
|---|---|
| 全屏底图 | `bg IMG FULLSCREEN`（宽高都关联父容器） |
| 关闭按钮 | `btnClose REF=Common.BtnClose DOCK=r,t`（永远贴右上，且需在安全区内） |
| 底部主 CTA | `DOCK=b` 或 `CENTERX` |
| 弹窗主体 | `CENTER` |
| 列表 | `FULLSCREEN` 或显式 `SIZE` |
| 1px 分割线 | `NOSCALE`（避免在非整数缩放下消失） |

### 14.3 安全区

- `.meta.json.safeArea: [left, top, right, bottom]` 定义刘海/圆角/手势条避让。
- Lint 检查：所有 `DOCK` 到边缘的**可点击元素**（按钮）必须落在安全区内。
- 背景层允许出血（超出安全区，铺满屏幕）。

---

## 15. 动画与 Transition

### 15.1 分工

| 类型 | 在哪做 | 说明 |
|---|---|---|
| 界面打开/关闭动画（弹窗缩放淡入） | FGUI Transition，或代码统一 | **不进 PSD** |
| 循环特效（呼吸、扫光、流光） | FGUI Transition 或 `MC` 序列帧 | PSD 只提供首尾帧或帧序列 |
| 复杂粒子/骨骼 | 运行时特效层，PSD 里用 `LOADER` + `GUIDE` 标注挂点 | |
| 数值变化动画 | 代码 | |

### 15.2 PSD 中如何标注

- 在组内放一个 `__anim` 隐藏组，用文本层写**人可读的动画描述**（工具忽略，供 UI 程序照做）：

  ```
  __anim（隐藏）
  └─ "打开：pnlMain 从 alpha0/scale0.9 → 1/1，300ms，BackOut；关闭：反向 200ms"
  ```

- 帧序列动画：组标 `MC FPS=24 LOOP`，子图层从上到下 = 帧序。

### 15.3 Transition 命名与保护

- Transition 命名：`t_open` / `t_close` / `t_loop_xxx` / `t_click`。
- 所有 Transition 写入 **preserve 清单**（见 20.3），PSD 重导时不删除。
- 虚拟列表的 item 内**禁止** Transition。

---

## 16. 多分辨率与资源倍率

| 决策 | 约定 |
|---|---|
| PSD 画布 | = 设计分辨率 1:1（1920×1080） |
| 出图倍率 | 默认 `sourceScale: 1`。若美术用 2x 画布作图，`sourceScale: 2` + FGUI 中设置 content scale = 2，**导出器自动把坐标/尺寸除以 2** |
| 是否出多套分辨率资源 | **不出**。统一出 1 套（按最高需要），靠 FGUI 全局缩放 + 九宫格适配。理由：多套资源 = 包体翻倍 + 维护地狱 |
| 低端机降级 | 通过图集压缩格式与 `SINGLE` 图降级策略实现，不由 PSD 侧处理 |
| 平板/超宽屏 | 靠 `FULLSCREEN` + 安全区 + 背景出血解决；需要特殊布局时用控制器 `layout`（`phone`/`tablet`） |

---

## 17. 命名总则与保留字

### 17.1 命名表

| 对象 | 风格 | 示例 | 禁止 |
|---|---|---|---|
| 包 | PascalCase | `Shop`、`BattleHud` | 下划线、中文 |
| 组件（顶层组） | PascalCase + 前缀 | `WndShopMain`、`BtnPrimary` | `shop main`、`界面1` |
| 元件（元素） | camelCase | `btnBuy`、`txtName`、`imgIcon` | 中文、空格、`-` |
| 图片资源 | `{Component}__{Element}` | `BtnPrimary__bg_up.png` | 中文、`#`、`&` |
| 控制器 | camelCase | `quality`、`selected` | `c1`、`控制器1` |
| 控制器页面 | 小写 | `on`、`green` | 大写、中文 |
| 多语言语言码 | ISO 639-1 | `zh`、`en`、`jp` | `cn`（用 `zh`） |

### 17.2 保留字（不可用作图层名/组名）

| 保留字 | 用途 |
|---|---|
| `_Shared` | 包内共享区 |
| `__` 前缀 | 参考区（工具完全忽略） |
| `title` | 按钮内文字元素固定名 |
| `bg` / `bar` / `grip` | 进度条/滑块固定子名 |
| `content` | 滚动容器内容 |
| `modal` | 弹窗遮罩 |
| `hit` | 扩大点击区 |
| `button` / `selected` / `disabled` / `lang` | 保留控制器名 |

### 17.3 前缀类型提示（可选但强烈推荐）

元件名带类型前缀，代码侧一眼可读：
`btn*` 按钮 · `txt*` 文本 · `img*` 图片 · `bar*` 进度 · `list*` 列表 · `icon*` 图标 · `pnl*` 面板 · `grp*` 容器 · `num*` 数字（位图字体）

---

## 18. Lint 校验清单（导出前强校验）

### 18.1 ERROR（阻断导出）

| 码 | 规则 |
|---|---|
| E001 | 画布尺寸 ≠ 设计分辨率 |
| E002 | 图层名含非法字符（`/ \ : * ? " < > |`）或中文标识符 |
| E003 | 组件内元件名重复 |
| E004 | `REF` 目标不存在，或目标未 Exported |
| E005 | 引用了依赖白名单之外的包（违反 3.2 依赖方向） |
| E006 | 存在调整图层（效果未烘焙） |
| E007 | 按钮底板缺 `9S`（宽 > 高且非固定尺寸） |
| E008 | List 的 item 未声明 `SIZE` |
| E009 | `LOADER` 组内残留像素图层 |
| E010 | 与 `Common`/`SharedUI` 中存在 hash 相同的像素但未标 `REF` |
| E011 | `Common.psd` 中出现对任何包的依赖 |
| E012 | 顶层组名不符合前缀体系（`Wnd`/`Pop`/`Pnl`/`Item`/`Tip`/`Comp`/`_Shared`/`__`） |
| E013 | 元素坐标非整数像素 |
| E014 | 存在循环依赖 / 常驻包依赖可卸载包 |
| E015 | 删除或改名了被其他 PSD `REF` 的组件/图片 |

### 18.2 WARNING（不阻断，需确认）

| 码 | 规则 |
|---|---|
| W101 | 文本未标 `I18N` |
| W102 | 奇数字号 |
| W103 | 单个组件元件数 > 80（考虑拆分） |
| W104 | 图片单边 > 1024 且未标 `SINGLE` |
| W105 | `SUGGEST_EXTRACT`：检测到可提取的重复结构 |
| W106 | `DUPLICATE_CROSS_PACKAGE`：跨业务包像素重复 |
| W107 | 包内图片总量接近图集容量 |
| W108 | 组件嵌套深度 > 5 |
| W109 | 使用了 `PIVOT`（非左上锚点） |
| W110 | 存在 `DEPRECATED` 图层 |
| W111 | `.meta.json` 缺失或使用默认值 |

### 18.3 执行方式

- 美术本地：提交 PSD 前跑 `lint.py Shop.psd`（可做成 Photoshop 插件按钮 / 双击 bat）。
- CI：git push 触发，PR 上直接贴 Lint 报告；ERROR 未清零则禁止合并。
- 报告格式：`html` + `json`，含缩略图定位（"第 3 层 `btnBuy` 缺 9S"）。

---

## 19. 工作流与职责边界

```
┌─────────┐   提交 PSD+meta    ┌──────────┐   导出   ┌──────────────┐
│  美术    │ ────────────────→ │  Lint CI │ ───────→ │ 中间资源+清单 │
│ (唯一源) │                   └──────────┘          └──────┬───────┘
└─────────┘                                                 │ 导入
     ↑                                                      ↓
     │ 修正                                          ┌──────────────┐
     └──────────── 违规报告 ←─────────────────────  │ FGUI 工程     │
                                                     │ (结构自动生成) │
                                                     └──────┬───────┘
                                                            │ 补充
                                                     ┌──────↓───────┐
                                                     │  UI 程序      │
                                                     │ 控制器/关联/   │
                                                     │ 动画/扩展类    │
                                                     └──────┬───────┘
                                                            ↓ 发布
                                                     ┌──────────────┐
                                                     │  运行时资源    │
                                                     └──────────────┘
```

| 角色 | 负责 | 禁止 |
|---|---|---|
| **美术/UI 设计师** | PSD 图层树、命名 TAG、视觉、九宫格标注、切图 | 直接改 FGUI 工程；用调整图层；复制通用组件像素 |
| **工具/TA** | 导出器、Lint 规则、图集配置、增量同步、常量生成 | 手工改单个界面"救火"（应改规则） |
| **UI 程序** | 控制器联动、Relation 微调、Transition、扩展类绑定、业务代码 | 改结构、改坐标、改图片（回 PSD 改） |
| **主程/架构** | 包依赖、加载卸载策略、常量表、命名保留字 | - |

**每日流程**：美术提交 → CI Lint（5 分钟内出报告）→ 通过后自动导出并 PR 到 `fgui/` 分支 → UI 程序 review 结构 diff → 合并 → 打包。

---

## 20. 版本迭代与增量同步

### 20.1 变更分类

| 类型 | 例子 | 影响 |
|---|---|---|
| **安全变更** | 改文案、改颜色、改图片像素（尺寸不变）、新增界面 | 直接同步，无需代码改动 |
| **结构变更** | 新增/删除/改名元件、改组件尺寸 | 需同步代码常量；改名走 20.2 |
| **破坏性变更** | 删组件、改控制器页面顺序、改包 ID | 需评审 + 全量回归 |

### 20.2 改名流程（禁止直接改）

1. PSD 里保留旧名图层 + 加 `DEPRECATED`，新增新名图层。
2. 导出后 FGUI 里同时存在新旧两个元件，代码切到新名。
3. 一个版本后删除旧图层。
   → 避免"改一次名，崩一片代码"。

### 20.3 增量同步的 preserve 清单

导出器重新写入组件时，**以下部分只读不删**（保存在 FGUI 组件 XML 中，通过 `customData.fguiPreserve` 标记）：

| 保留项 | 说明 |
|---|---|
| Relation（手工补充的） | TAG 生成的仍会被覆盖 |
| Transition | 全部保留，除非对应元件被删除 |
| 自定义控制器（非 PSD 声明的） | 保留，但页面顺序不变 |
| `customData` | 保留并合并 |
| 扩展类绑定（如 `ShopBuyBtn extends UIButton`） | 保留 |
| 组件的 `Exported` 勾选 | 保留 |

**删除策略**：
- PSD 里删掉的元件 → FGUI 里标记为 `__orphan_xxx` 并隐藏，**不直接删除**（防止误删导致代码崩溃），一个版本后由清理脚本统一删。
- 图片同理：移到 `__orphan/` 目录，Lint 报告列出可清理项。

### 20.4 版本记录

- 每个 `.meta.json` 的 `version` 递增；导出时写入包的 `customData.srcVersion`。
- 运行时可通过 `UIPackage.GetByName("Shop").customData` 读到源版本，便于线上问题定位"是哪个版本的 UI"。

---

## 21. 完整示例

### 21.1 `Common.psd`（1920×1080）

```
Common.psd
├─ 👁‍🗨 __meta
├─ 👁 BtnPrimary BUTTON                          → Common.BtnPrimary [Button, Exported]
│   ├─ bg@up        IMG 9S=24,24,24,24
│   ├─ bg@down      IMG 9S=24,24,24,24
│   ├─ bg@disabled  IMG 9S=24,24,24,24 GRAY
│   ├─ title        TXT FONT=title SIZE=28 COLOR=#FFFFFF ALIGN=c VALIGN=m
│   └─ hit          GRAPH ALPHA=0 TOUCH
├─ 👁 BtnClose BUTTON                            → Common.BtnClose [Button, Exported]
│   ├─ icon@up      IMG
│   ├─ icon@down    IMG
│   └─ hit          GRAPH ALPHA=0 TOUCH
├─ 👁 BtnTab BUTTON                              → Common.BtnTab [Button, Exported]
│   ├─ bg@up        IMG 9S=16
│   ├─ bg@selected  IMG 9S=16
│   └─ title        TXT FONT=body SIZE=26
├─ 👁 FrameWindow COMP 9S=40,40,40,40            → Common.FrameWindow [Exported]
├─ 👁 BarProgress PROGRESS                       → Common.BarProgress [Exported]
│   ├─ bg IMG 9S=8
│   └─ bar IMG 9S=8
├─ 👁 CellEmpty COMP                             → Common.CellEmpty [Exported]
│   ├─ imgIcon IMG
│   └─ txtDesc TXT I18N=ui.common.empty
├─ 👁 IconCoin  IMG ATLAS=icons                  → Common.IconCoin [Image, Exported]
└─ 👁 ImgDivider IMG TILE                        → Common.ImgDivider [Image, Exported]
```

### 21.2 `Shop.psd`（1920×1080）

```
Shop.psd   (meta: package=Shop, depends=[Common], loadPolicy=ondemand)
├─ 👁‍🗨 __meta
├─ 👁‍🗨 __canvas
│
├─ 👁 WndShopMain                                → Shop.WndShopMain [Window]
│   ├─ bg           IMG JPG FULLSCREEN
│   ├─ frame        REF=Common.FrameWindow?w=1600&h=900
│   ├─ txtTitle     TXT FONT=title SIZE=40 COLOR=#FFD700 I18N=shop.title
│   ├─ btnClose     REF=Common.BtnClose DOCK=r,t
│   ├─ grpTabs
│   │   ├─ tabHot   REF=Common.BtnTab?title=热卖&selected=1
│   │   ├─ tabItem  REF=Common.BtnTab?title=道具
│   │   └─ tabGift  REF=Common.BtnTab?title=礼包
│   ├─ listGoods LIST VERTICAL GAP=8 VIRTUAL ROWS=4
│   │   └─ ItemGoods SIZE=180,220                → Shop.ItemGoods
│   │       ├─ bg        IMG 9S=12
│   │       ├─ icon      LOADER URL=item/{id}
│   │       ├─ txtName   TXT FONT=body SIZE=24
│   │       ├─ pnlPrice  REF=.CompPriceTag        ← 包内共享引用
│   │       └─ btnBuy    REF=Common.BtnPrimary?title=购买
│   ├─ pnlEmpty     REF=Common.CellEmpty?text=暂无商品 CENTER
│   └─ barCurrency  REF=SharedUI.CompCurrencyBar DOCK=l,t
│
├─ 👁 WndShopBuy POP                             → Shop.WndShopBuy [Window]
│   ├─ modal        GRAPH COLOR=#000000 ALPHA=60 FULLSCREEN  → 自动生成
│   ├─ frame        REF=Common.FrameWindow CENTER
│   ├─ icon         LOADER URL=item/{id}
│   ├─ txtName      TXT
│   ├─ pnlPrice     REF=.CompPriceTag            ← 与上面共用同一组件
│   ├─ numCount     TXT FONT=num SIZE=32         ← 位图字体数字
│   ├─ btnMinus     REF=Common.BtnSecondary
│   ├─ btnPlus      REF=Common.BtnSecondary
│   └─ btnConfirm   REF=Common.BtnPrimary?title=确认购买
│
└─ 👁 _Shared                                    → 不生成组件
    ├─ 👁 CompPriceTag                           → Shop.CompPriceTag [Exported 包内]
    │   ├─ imgCoin  REF=Common.IconCoin          ← 不重复导出金币图
    │   ├─ numPrice TXT FONT=num SIZE=26
    │   └─ tagDiscount@zh IMG                    ← 多语言角标（生成 lang 控制器）
    └─ 👁 imgCoinBg  IMG 9S=8                    → Shop.imgCoinBg [包内共享图片]
```

### 21.3 生成结果对照

| 产物 | 内容 |
|---|---|
| 包 `Shop` | 组件：`WndShopMain`、`WndShopBuy`、`ItemGoods`、`CompPriceTag`；图片：仅本包独有的 12 张 |
| 不生成的图片 | `BtnPrimary` 底图、`IconCoin`、窗口框 —— 全部来自 `Common` 引用，**零重复** |
| 控制器 | `WndShopMain` 无；`Shop.ItemGoods` 无；`Common.BtnPrimary`：`button`(up/down) + `disabled` |
| 依赖 | `Shop → Common`（自动），若用了 `SharedUI.CompCurrencyBar` 则 `Shop → SharedUI → Common` |
| 图集 | `Shop_atlas0`（本包 12 张图）、`Common_atlas0`、`Common_icons` |

### 21.4 代码侧

```csharp
// 常量由导出器生成，禁止手写字符串
UIConst.Shop.WndShopMain;
UIConst.Common.BtnPrimary;

var wnd = UIPackage.CreateObject(UIConst.Shop.Pkg, UIConst.Shop.WndShopMain).asCom;
var btnBuy = wnd.GetChild("btnBuy").asButton;
btnBuy.title = "立即购买";
btnBuy.GetController("disabled").selectedIndex = 1;   // 禁用
```

---

## 22. 附录

### 22.1 TAG 速查卡（给美术贴在工位上）

```
【类型】IMG TXT RICH GRAPH LOADER MC BUTTON PROGRESS SLIDER SCROLL LIST TREE
        COMBOBOX COMP INLINE REF MASK WINDOW GUIDE DEPRECATED KEEP
【状态】@up @down @over @selected @disabled @zh @en @页面名
【布局】FULLSCREEN CENTER CENTERX CENTERY DOCK=r,t NOSCALE FIXED
【图片】9S=l,t,r,b TILE NOTRIM JPG QUALITY=80 PNG8 SINGLE ATLAS=n ALPHA=n
【文本】FONT=key SIZE=n COLOR=#RRGGBB BOLD ALIGN=l/c/r VALIGN=t/m/b
        STROKE=2,#000 SHADOW=1,1,#000 WORDWRAP I18N=key INPUT MAXLEN=n
【其他】SIZE=w,h PIVOT=x,y TOUCH NOTOUCH GRAY VISIBLE=false NAME=x DATA=k:v
        CTRL=name  FPS=n LOOP VIRTUAL GAP=n ROWS=n ITEM=Pkg.Comp URL=x
```

### 22.2 上线前检查清单

- [ ] 所有 PSD 跑过 Lint，ERROR = 0
- [ ] `Common` 包无外部依赖，全部 Exported
- [ ] 无模块间横向依赖（依赖图无环）
- [ ] 全工程图片 hash 索引中无跨包重复
- [ ] 每个 `ondemand` 包可独立加载/卸载（无悬空引用）
- [ ] 图集无超 2048，无 `SINGLE` 图混入图集
- [ ] 所有按钮底板已 `9S`
- [ ] 所有文本有 `I18N`（或已确认硬编码）
- [ ] 常量文件已生成且与代码一致
- [ ] 低端机内存压测（全模块打开一遍后卸载，内存回落）

### 22.3 常见错误 Top 10

| # | 错误 | 后果 |
|---|---|---|
| 1 | 直接复制通用按钮的像素到业务 PSD | 图集重复，改样式要改 N 处 |
| 2 | 用调整图层做阴影 | 导出后阴影丢失 |
| 3 | 忘记给拉伸底板标 `9S` | 文字变长时底板变形 |
| 4 | 组件名/元件名用中文 | 工具无法解析，代码无法访问 |
| 5 | 在 FGUI 里手动挪坐标"微调" | 下次导入被覆盖，白做 |
| 6 | 包之间互相引用 | 卸载时悬空引用崩溃 |
| 7 | 忘记勾 Exported | 跨包 REF 失效 |
| 8 | List item 不写 `SIZE` | 虚拟列表滚动区域算错 |
| 9 | 把道具图标画进 PSD | 图集体积爆炸，且无法动态换 |
| 10 | 控制器页面顺序改动 | 代码按 index 设值，全错位 |

### 22.4 v1 未覆盖 / 待定（需要你拍板）

| 议题 | 选项 | 建议 |
|---|---|---|
| 是否需要 `SharedUI` 中间层 | 要 / 不要（只留 Common + 模块） | 中型项目可省；**大型项目建议要** |
| 导出器自研 vs 基于现有方案二次开发 | 自研（PSD 解析库 + 规则引擎）/ 半自动（美术按规范手工搭 FGUI） | 自研，回本点在 20 个界面之后 |
| 是否用 Photoshop 的"图层复合(Layer Comp)"表达界面状态 | 用 / 不用（用 `@state`）| 用 `@state`，Layer Comp 无法被脚本稳定读取 |
| 文本多语言是否走 FGUI 内置 i18n | FGUI 内置 / 自建 | 自建（便于与游戏其他系统统一） |
| 是否生成代码常量与绑定类 | 全生成 / 只生成常量 / 不生成 | 生成常量 + 组件字段骨架 |
| 图集压缩是否纳入本规范 | 纳入 / 交给构建管线 | 交给构建管线（本规范只管到 PNG/JPG） |
| 3D / 特效 / 视频 挂点 | 用 `LOADER` + `GUIDE` 标注 | 建议统一挂点命名：`anchor_effect_1` |

