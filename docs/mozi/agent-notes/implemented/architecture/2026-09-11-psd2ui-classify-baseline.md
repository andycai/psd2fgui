# Agent Note: 把屏幕根与显示名收敛进组件树成为唯一拼装基准

Status: implemented

## 问题

解析内核把一份 PSD 如实描述成图层树，它的顶层是十六个并列节点，因此解析结果是**一片森林**而不是一棵树。分类阶段早期只把每个节点判成组件类型并照抄这份结构，于是组件树同样是一片森林。三端生成器各自把「顶层节点」当成一个屏幕，Unity 生成十六份各带画布缩放的 prefab、FairyGUI 生成几十份互相引用的组件，没有任何产物代表一块完整界面；产物中的节点又全是内部 id（例如 n000017），在编辑器里无法定位「哪个是滑块」。

要修的是两件彼此独立但都必须落在同一份基准上的事：组件树要有唯一屏幕根，节点要有可读显示名。真正要回答的架构问题是**这两件信息写在哪里、由谁派生**——是写进组件树本身，还是旁路成第二份文件，还是让三个生成器各自补一次。

本记录补充 [解析内核记录](2026-09-10-psd2ui-parse-kernel.md) 中「分类层与生成器只消费统一组件树」这一决策的落地形态。

## 决策

### 屏幕根直接写入组件树

组件树新增一个**派生**根节点，覆盖整块画布，原先的解析顶层节点全部成为它的直接子节点。树从森林变成单根树，三个生成器读到的就是一份完整界面。

- 根 id 由 src/psd2ui/classify/screen.py 的 screen_id(ir) 产生：在 screen、screen_2、screen_3…… 中取首个不在 ir.nodes 里的标识，避免与真实图层冲突。
- 根记录为 type=container、bbox=[0, 0, canvas.width, canvas.height]、children=ir.root、derived=true，证据是 feature=kind、value=canvas。
- 根由 derive_screen_node(ir, node_id) 与固定的 screen_verdict(node_id) 构造，只读不写，**不改变任何原有节点的坐标或父子关系**。

### 显示名在分类阶段派生且文档级唯一

src/psd2ui/classify/naming.py 在分类阶段一次性派生全部显示名并写进组件树，三个生成器只读不算。

- clean(name) 把不匹配 [A-Za-z0-9_-] 的每个字符替换为下划线、合并连续下划线、去掉首尾下划线，保证结果可安全用作文件名、资源名与对象名。
- 清洗结果为空时回退为组件类型名；屏幕根的显示名固定为 Screen。
- 遍历顺序固定为 (screen_id, 然后 ir.order())，冲突按 _2、_3…… 依次递增到首个未占用名。
- 唯一性范围取**文档级**而非仅同一父节点：三端都把显示名用作资源名（Unity prefab 文件名、FairyGUI 包内组件名），资源名的作用域是整个文档/包，一次做到文档级可让三个生成器都不必各自发明消歧后缀。
- 显示名属于**标注通路**：它读 ir.names，但 DECISION_FEATURES 不含它，measure() 的 name_hint 只被后缀分类器使用，因此自动模式在清除名称后判定完全不变。

### 无条件派生屏幕根

早期写法是「ir.root 恰好一个节点时不新增根」，但那样根边界会等于那个图层的大小而不是画布，与「根边界覆盖整块画布」在其它文档上冲突。最终改为**始终派生**：不提供开关，ir.root 只有一项时同样派生，于是不变量收敛为一条——根边界恒等于画布，解析出的每个顶层节点都是它的直接子节点。

派生发生在分类器返回结果**之后**（src/psd2ui/commands/classify.py）：先由分类器在无名称输入上完成判定，再读取原始图层名计算显示名并重建树。判定始终看不到显示名。

## 数据契约

- 02-classify/component-tree.json 的 schema 递增为 psd2ui.component-tree/2。
- 每个节点新增三个字段：name（非空、文档级唯一的显示名）、layer（原始图层名，派生节点为空字符串）、derived（是否为派生节点）。name 与 layer 合起来就是 FRD AC-11 要求的 id 到显示名到图层名映射，因此不另开映射文件。
- root 变为**单元素**数组（如 ["screen"]），读取方不得再假设它是多元素。
- 02-classify/classification.json 与 02-classify/unknown-components.json 的 schema 与语义不变；派生根没有判定，不进入这两份产物。
- validate_tree 签名扩展为 validate_tree(tree, expected_order, expected_nodes=None, derived=())：派生节点从 IR 比对集合中排除，但必须可达、type 为 container、证据非空；新增断言「每个节点 name 非空」「name 全树唯一」「root 恰好一项」「节点顺序为 derived 加 IR 深度优先序」。ComponentTree 新增 derived_ids 承载派生节点。
- 黄金判据 `pyproject/scripts/check_golden.py` 继续只比较 type、children、bbox 与 root；name、layer、derived **刻意不比较**——两种模式的显示名必然不同，纳入比较会让判据恒失败。

## 曾考虑的替代方案

**另开一份 screen.json 旁路文件。** 落选原因是三个生成器都要各自读第二份输入、各自拼一次同一棵树；一旦某个生成器漏拼或拼错，产物之间就不再可比。拼装基准的权威只有一处才可验证。

**把组件树交给各生成器自行补根。** 落选原因同上，且会让拼接规则出现三份实现，直接违背「生成器只消费统一组件树」这一贯穿性约定。

**把覆盖全画布的背景图层 n000000 提升为根。** 落选原因是它是个 image 节点：提升会改变它自己的类型与语义；而且「顶层恰好有一个与画布等大的图层」只是本样本的巧合，不是可依赖的结构事实。

**只在有多个顶层节点时才派生根。** 落选原因是根边界随后取决于分支——多根时是画布，单根时是那个图层——同一份契约出现两种结果。无条件派生让不变量只剩一条，代价是对单根文档多一个空容器。

**各生成器自行从 01-parse/layers.json 取名。** 落选原因是清洗与消歧会被实现三遍，三端可能给出不同名字，而三端一致正是本版要修的东西。

**保留后缀词表剥离（例如 BlueBt.btn 显示为 BlueBt）。** 落选原因是它让显示名依赖后缀词表，而词表是分类规则的一部分；显示名一旦依赖规则，自动模式与后缀模式就会给出不同名字，把标注混进了判定。清洗规则保持与词表无关。

**显示名直接用原始图层名。** 落选原因是 ref VbarBG.vbarbg 含空格、Mark.img.mark 含点，直接做文件名会在 Unity 与 FairyGUI 两侧产生不确定的转义行为。

## 后果

**收益**：拼装基准只有一处权威，三个生成器读到同一棵单根树；产物里每个节点都有可回溯到设计稿的可读名字；判定与标注彻底分离，自动模式在名称被清除后仍给出相同结构（FRD AC-8）；显示名消歧顺序固定，同一输入两次运行逐字节相同（FRD AC-12）。

**代价**：组件树 schema 递增为第二版，旧 schema 的消费者会显式失败而不是静默错读，三个下游切片必须同步更新；每个产物在真实图层之外多一个派生节点，下游必须尊重 derived 标记而不能把它当作真实图层导出。

**已知风险**：显示名进入文件与对象命名后，跨切片的名称作用域由本切片单方面定义为文档级，若某个生成器需要包级隔离需自行加前缀；样本上 50 个图层名有 5 组重名，文档级唯一与同层唯一在本样本结果一致，规则对两者都成立，但更强的范围尚未在其它文档上验证。

**验证**：uv run --project pyproject pytest pyproject/tests/classify -q（170 项通过）；uv run --project pyproject psd2ui classify --out artifacts/demo --mode suffix、--mode auto、--mode auto --scramble-names 均退出码 0；uv run --project pyproject python pyproject/scripts/check_golden.py artifacts/demo 输出 golden check 一致（51 节点在 type、children、bbox 上相同）；`pyproject/tests/classify/test_determinism.py` 断言两次分类的 02-classify 与 manifest.json 逐字节相同。屏幕根唯一性与坐标不变由 pyproject/tests/classify/test_screen.py 覆盖，显示名清洗、回退、文档级消歧与确定性由 pyproject/tests/classify/test_naming.py 覆盖。
