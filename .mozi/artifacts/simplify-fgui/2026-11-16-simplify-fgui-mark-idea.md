## 简化方案讨论

我们头脑风暴一下，先不要改代码，我们讨论一下解决方案，然后给出解决方案的结果，等我来确认，讨论的内容如下：

我希望是能做更多的简化，能约定的就不要用规则和标签等增加操作的成本，以下只是我想到的，没想到的你来补充。

### 第一个问题

想要去掉 #lib 和 #screen 标签，通过目录名和 PSD 文件名的约定来简化，我的想法 PSD 的源文件目录结构如下：

>    art/
>
> ├─ library/LibBackgrounds.psd                   ← 单个文件时作为一个公用库时， LibBackgrounds 对应一个 FairyGUI 包
>
> ├─ library/LibCommon/Common.psd                 ← 整个目录作为公用库时， 目录名 LibCommon 为包名，目录下的所有 PSD 文件会合并成一个 FairyGUI 包
>
>    ├─ library/LibCommon/Buttons.psd                 ← 整个目录作为公用库时， 目录名 LibCommon 为包名，目录下的所有 PSD 文件会合并成一个 FairyGUI 包
>
> ├─ library/LibCommon/Icons.psd                   ← 整个目录作为公用库时， 目录名 LibCommon 为包名，目录下的所有 PSD 文件会合并成一个 FairyGUI 包
>
> ├─ library/LibShop/Backgrounds.psd                 ← 公用库 LibShop，其下的所有 PSD 文件会合并成一个 FairyGUI 包
>
> ├─ screens/Setting.psd                                 ← 设置界面
>
> ├─ screens/Shop/ShopMain.psd                           ← 商店主界面
>
>    └─ screens/Shop/ShopDetail.psd                         ← 商店详情面

指定一个 PSD 目录，如 art，第一，其下的子目录下的 library 目录约定是公用库，而且每个公用库一个目录，目录下可以有多个 psd，最终会把所有 psd 合并成一个 FairyGUI 的包。第二，screens 目录约定是界面，每个 psd 是一个独立的界面，也是一个独立的 FairyGUI 包，可以是在 screens/ 目录下，也可以在其子目录下。

### 第二个问题

跨文件复用能否进行简化，现在是使用组和智能对象都有，能否只使用智能对象来作为跨文件的组件公用的约定？需要方便美术人员方便操作，复制或者拖拉就能使用等

### 第三个问题

导出的 FairyGUI 的包里面的图片、组件名称以及界面的组件实例的实例名称的简化和统一有没有简化的方案？现在的问题是，组件和图片的名称好像都是hash码，而实例的名称基本都是中文名称，这两个都是存在问题，第一个是不可读，要点进去才能知道是什么；第二个是代码使用的时候会出问题，我认为应该是使用英文名加上前缀的类型，如btn等。

---

# 结论（2026-11-16 已确认）

下面每一条都经过逐条确认，替代上文讨论中的旧提议。**改代码前的唯一依据就是这一节。**

## 1. 类型由目录决定，文件名只给名字

| 路径 | 类型 | 包名 |
|---|---|---|
| `art/library/LibCommon/Buttons.psd` | 库 | `LibCommon`（该目录下所有 PSD 合并成一个包） |
| `art/library/LibBackgrounds.psd` | 库 | `LibBackgrounds`（直挂 `library/` 的单文件） |
| `art/screens/Setting.psd` | 屏 | `Setting`（整画布一屏） |
| `art/screens/Shop/ShopMain.psd` | 屏 | `ShopMain`（子目录只用于整理） |

- 判定只有三条：`library/<X>/` → 库、包名 `<X>`；`library/<X>.psd` → 库、包名 `<X>`；`screens/**/<X>.psd` → 屏、包名 `<X>`。都不匹配就报错，不猜。
- **文件名里的 `#` 不解析，没有任何语法含义**（原方案的 `#lib`/`#screen` 文件名前缀已取消）。因此 `Screen#ShopMain.psd` 这种命名要直接去掉前缀，否则 `#` 会原样进包名。
- 库目录下的文件名不参与任何命名：**文件数 ≠ 包数**，PS 卡了就多切文件，不产生新包。
- 注意代价：FGUI 的包是原子加载单位，目录 = 运行时加载粒度。上千图标塞一个包，主界面会把它们全部载入显存，切目录要按「运行时是否一起用」。
- `#lib`/`#screen` 三个读者必须同步改：`pyproject/src/psd2ui/structure.py`（`check_tree`）、`pyproject/src/psd2ui/uiir/screens.py`（`_marked_scopes`）、`pyproject/src/psd2ui/library.py`（`_package_groups`）。

## 2. 组是组件，智能对象是静态件 / 唯一源

- 库 PSD 的**顶层组 = 组件**，组名 = 组件名。容器规则复用 `pyproject/src/psd2ui/library.py:208` 的 `document_root`（顶层唯一一个子层全是组的组 = 透明容器，否则顶层组就是组件）。
- 智能对象承载两种东西：像素件（非 PSD payload → image）、以及「唯一源、改一处全变」的链接 SO（链接路径在 `library/` 下 → 实例）。
- 屏内一次性结构 = 普通组，不需要标记。
- 因为链接 SO 只能指向整个文件、不能指向文件内的组，「一文件一组件 + 只用 SO」的路线彻底放弃（美术的库组件有几百上千个，一文件一组件会让 PS 卡死）。

## 3. 引用识别：三把钥匙，名字永不参与

`pyproject/src/psd2ui/uiir/build.py:380` 的 `library_copies` 现在只认内容哈希，改为三层，全部只看内容：

| 屏里的组 vs 库组件 | 判定 | 产物 |
|---|---|---|
| 内容完全一致 | `group_fingerprint` 命中 | 实例，无覆盖 |
| 只有文字不同 | `group_shape`（结构指纹，不含像素）唯一命中，且差异全在文字层 | 实例 + 文字覆盖 |
| 差异含美术（颜色/图片/尺寸） | 结构命中但差异不可表达 | **本地组** + `LIB_COPY_DIVERGED` 警告 |
| 结构也对不上 | 无命中 | 本地组 |

- 分工明确：**`component` 字段是身份，`instance` 字段是标签，图层名自由**（`pyproject/src/psd2ui/uiir/build.py:1220-1235`）。同一库组件的多个 placement 可以各叫各的（确认/取消），互不影响。
- 名字只在结构指纹撞车（同尺寸、仅颜色不同的两个库组件）时当 tiebreak 提示，永不作为身份。仍不唯一 → `LIB_AMBIGUOUS`，要求美术把两个库组件做成结构可区分。
- 差异含美术时**必须退回本地组**：不能为了少存一份像素把美术改动静默吞掉。
- 两个实例都不改名 → `disambiguate_instance_names`（`pyproject/src/psd2ui/generate/fgui_ir/generator.py:920`）加计数后缀 + 记录，不阻断。
- 不加 `#local` 标记：想故意做成本地模板，改结构或改美术即可。

## 4. 库文件的 uid 用包名段

- `pyproject/src/psd2ui/uiir/identity.py` 的 `layer_uid(doc, layer_id)` 里 `doc` 是相对路径，导致在 `LibCommon/` 内搬文件（PS 性能优化）会换 uid → 换 `item_id` → 编辑器引用与 Transition 全断。
- 改为：库文档参与 uid 计算时，doc 段用**包名**代替文件路径；补一条同包 lyid 冲突检测。跨包搬 = 换 id，这是正确行为。
- 合并后的包内组件名必须唯一（FGUI 包内没有子目录可躲）：冲突时报错并指出两个来源文件，**不自动加前缀**（前缀会随文件移动漂移）。

## 5. 命名：id 保持哈希，name 变成可读

- item id 继续是哈希（`item_id(package, uid)`，8 位 base36），不动。
- 资源 `name` = `<类型前缀>_<英文名>`，如 `btn_confirm`；组件文件名随之变成 `btn_confirm.xml`（`_file_segment` 已经在显示名是 ASCII 时直接用显示名）。
- 实例名一律 ASCII。中文 → 拼音，`pypinyin` 目前不在依赖里，需要加进 `pyproject/pyproject.toml`。
- 多音字：`heteronym=True` 有多个读音 → `NAME_AMBIGUOUS` 警告，列出候选读音与选定值；两个中文名折出同一拼音 → `NAME_CONFLICT`。
- 库组件建议直接在 PSD 里写英文组名（写一次，之后不再碰）；中文只出现在屏内图层上。
- 生成 `<Package>Ids.cs`（id → 名字常量），工程师要稳定引用时用常量，不依赖名字。
- 前缀词表复用现有 8 个角色码 `btn/toggle/slider/combo/input/scroll/list/loader/movie`（`pyproject/src/psd2ui/generate/fgui_ir/mapping.py` 的 `ROLE_TYPES`），加 `img/txt/group/comp/item`。

## 6. 删 `#comp`，保留三种标记

- 删除 `#comp`：屏内要复用的结构本来就该下沉到库，跟本模型重复。
- 保留且只保留三种，都是「写一次、写一次就够」：`@up/@down/…` 状态、`#slot=` 槽位、`#override=` 覆盖。
- **`#keep` 保留**：`pyproject/src/psd2ui/uiir/document.py:179` 的 `_is_kept` 六个条件不动。理由：大量界面图片/组件一开始就是隐藏的，但仍然需要导出。语义仍是「隐藏默认不导出，`#keep` 是唯一例外」。

## 7. 迁移与实施切片（尚未开工）

每片结束都可验证，按此顺序：

1. **路径约定**：`screens.py`/`library.py`/`structure.py` 三处 reader 改读路径；退役 `SCREEN_PACKAGE`/`LIBRARY_PACKAGE` 标记码、`PACKAGE_NESTED`、`PACKAGE_MARKER_NOT_GROUP`、`PACKAGE_NAME_EMPTY`。验证：`uv run --project pyproject pytest -q`（`pyproject/tests/uiir/test_screens.py`、`pyproject/tests/test_library.py` 是主要冲击面）。
2. **库容器变顶层**：`library_group_components`（`build.py:419`）改收顶层组；`#lib` 收集分支退役。
3. **识别三层**：新增 `group_shape`；`library_copies` 返回匹配种类；`_overrides`（`build.py:1424`）增加「与定义 diff 出的文字覆盖」来源并与 `#override=` 合流；新增 `LIB_COPY_DIVERGED`/`LIB_AMBIGUOUS`。顺带修：组拷贝分支（`build.py:1256-1270`）缺 `component_id`/`slots`/`component_states`，与 SO 分支（`build.py:1236-1253`）统一。
4. **库 uid 用包名段** + 同包 lyid 冲突检测。
5. **命名**：资源名与实例名、`pypinyin` 依赖、`NAME_AMBIGUOUS`/`NAME_CONFLICT`、`<Package>Ids.cs`。
6. **删 `#comp`** 与文档同步（`docs/psd-spec.md`、`docs/PSD转FairyGUI生产方案_v2.md` 里 `#lib|#screen` 出现 130+ 处）。

art 素材迁移：`art/library/通用按钮库.psd`、`art/library/UICommon.psd`、`art/screens/uiir_fgui_demo.psd` 需要去掉图层标记、改成目录约定；`art/screens/ugui-demo.psd` 的 v1 后缀（`_btn`/`_tg`/`_sv`）用 photocraft 转成新标记。实测参照：同一份 `art/screens/ugui-demo.psd`，`--engine legacy` 出 12 个组件 + Screen，`--engine ir` 只出 Screen —— 差别就是 v1 后缀，转换即对齐。

## 8. 已知风险

- `art/library/通用按钮库.psd` 的智能对象内部有 `@up/@down/@disabled` 与 `#slot` 层，但 IR 今天不读 SO 内部，`ir["states"] == {}`（只有 `art/library/index.json` 记了 `states`）。若组件改为组载体，这个问题自然消失；仍用 SO 的静态件不受影响。
- 结构指纹撞车频度未知，决定 `LIB_AMBIGUOUS` 的打扰程度。
- 「仅文字不同」的判定覆盖率未实测：多行文本、富文本层的属性是否稳定可比，需在 `art/screens/uiir_fgui_demo.psd` 上验一次。