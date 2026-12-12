# 图稿规格与索引

JSON 为 UTF-8。参考 [合成样例](../assets/example.json)。所有坐标在 SVG viewBox 用户单位中，原点位于左上，x 向右、y 向下。每个科学对象用唯一英文 ID，允许数字、点、下划线和连字符，首字符为字母或下划线。对象的 `refs` 指向 `sources`。科学对象的定位应细到原文页码、图号、段落、表格行列或已有图稿里的对象。纯排版元素可以显式标为 `decorative: true`。

## 公共字段

| 字段 | 用途 |
| --- | --- |
| `title, version` | 内部图名与图稿版本 |
| `view: [w,h]` | 画布坐标，默认 1000 × 620 |
| `width_mm, height_mm` | 物理尺寸，默认宽 180 mm，高按比例。显式指定时保持与画布相同宽高比 |
| `font, background` | 字体族与底色。默认通用无衬线字体、白色。可用 `transparent`。有明确字体要求时填写实际字体族 |
| `sources` | 来源 ID 映射，值包含 `file, locator`，可补充 DOI、原始版本、输入文件哈希、摘录或核对事项 |
| `uncertainties` | 冲突、证据缺失、未核对事项及其影响 |

## 结构、关系和标注

- `regions` 和 `nodes` 的项用 `id, x, y, w, h, refs`。可加 `label, size, shape, radius, fill, stroke, line_width, dash`。形状可用 `rect`、`ellipse` 或双线矩形 `membrane`。用 `parent` 指向包含区域的 ID，校验边界。标签按显式换行布置。用 `geometry` 定制通道、装置或局部结构，其项有 `id, refs, tag, attrs`，形状支持 path、polygon、polyline、line、circle、ellipse、rect，可指定 `fill, stroke, line_width, layer`。图层为 regions、entities 或 annotations。
- `edges` 用 `id, from, to, kind, refs`。端点必须是 nodes 中的稳定 ID。一般移动/时序用 `flow`，促进/激活用 `activate`，抑制用 `inhibit`（T 形端），虚线开口端用 `inferred`，双向用 `reversible`，无端点符号用 `association`。需要区分同形箭头时使用关系标签或图例。可用 `label, label_at, size, line_width, dash`。折线用 `via: [[x,y],...]`。默认边界吸附在节点上，可用 `start, end` 显式指定。跨区室通路应同时核对两端和跨越的边界。
- `labels` 用 `id, label, x, y, refs`。坐标以文案基线为准，可选 `size, anchor, bold, fill`。子图标题、图例或比例尺由案例需求决定。比例未知时可标明示意图，比例尺需由真实尺度计算或从原图忠实保留。长标签检查文字边界，图形过密时显式调整布局。

## 数据图

`charts` 支持散点、折线、分组柱、已报告统计量的箱线图和长表热图。各图共用 `id, kind, file, x, y, w, h, x_column, x_label, y_label, refs`。前三种图用系列数组 `series`，箱线图和热图的专用字段见下文。表路径相对于规格文件，也可用绝对路径。默认 CSV UTF-8，TSV 按扩展名判断，可用 `encoding` 与单字符 `delimiter`。列名区分大小写。

- 每个 `series` 用 `id, label, column` 绑定原始列，可覆盖 `refs, color, marker, dash`。可用标记 circle、square、diamond、triangle、cross、ring。长表的 `group_column` 要为每个序列声明 `group`，颜色/图例项由同一份配置驱动。观察到的分类与声明的分类必须一致。
- `x_kind` 默认 `numeric`。分类按首次出现顺序，可用 `categories` 修改该顺序。数值轴可用 `x_domain, y_domain, x_ticks, y_ticks`，显式范围必须覆盖全部数据。柱状图包含零基线。若原图使用断轴、复杂统计注记或步骤连线，使用明确的来源值通过原生绘图或扩展程序表达，记录相应映射。
- `missing: "gap"` 明确允许空值或 `missing_values` 声明的缺失标记，折线在缺失点断开。默认遇到空值即报错。折线按 x 排序，柱和线禁止同系列同 x 重复。默认刻度和图例可重排，建议指定 `legend_at: [x,y]`，也可用 `legend_step, y_label_offset`。各系列的数据记录含 CSV 行号、原始值、数值、列名及对应图形 ID。

### 从原始列绘制纵向误差线

散点、折线和分组柱均支持每个系列单独指定 `error`，列名对应同一行的原始数据。两种配置示例如下。

```json
{"id":"control","label":"对照","column":"mean","error":{"mode":"delta","column":"sem","label":"±SEM"}}
```

```json
{"id":"treated","label":"处理","column":"estimate","error":{"mode":"bounds","low_column":"ci95_low","high_column":"ci95_high","label":"95% CI"}}
```

`delta` 使用非负半宽，端点为中心值减去和加上半宽。`bounds` 直接使用表中的上下端点，可以不对称。将来源对误差的定义定位到系列或图表的 refs，图例会显示 error.label。纵轴覆盖所有实际端点，分组柱的误差线位于各柱中心。每条误差线都有可单独选取的 SVG 路径，data_mapping 中同一数据行的 error 保存原始列值、计算端点与路径 ID。重复数、SD、SEM 或置信水平按材料记录。

误差列缺失、非数值、负半宽、上下界颠倒、显式轴域裁掉端点均会报错。采用 `missing: "gap"` 时，中心值存在但某个误差单元为空，保留该观测并记录缺失列，图上省略此处误差线。中心值缺失沿用原缺口规则。

## 区室与多实例

`regions[].shape="membrane"` 绘制双线矩形边界，`membrane_gap` 为两线间距（SVG 用户单位，默认 5）。跨膜节点用 `shape:"rect", transmembrane:true, membrane:"区室ID"`，其矩形需跨过同一侧两条线；膜 ID 记录在证据中，穿膜处有一条深色带。位于区室内部的普通节点使用 parent。边的 crosses 数组列出实际跨越的膜 ID，边的来源定位须支持跨越关系。程序沿连线逐段求交，回执在 elements 中给出各膜交点。端点仅落在壁面时，按接触关系描述。

节点 `count` 默认为 1。使用大于 1 的整数后，同一个包围框内绘制错开的副本，各有 SVG ID 和实例序号，主节点证据的 instances 列出每个副本的范围。实例数应来自原文；面板中同一对象出现多次时先判断是否代表不同状态。

## 分布、矩阵和比较

三种绘制方式均见[合成规格](../assets/compartment.json)。坐标、标签和来源字段沿用现有规格。文中给出记录所用的单位、条件和图例定义。

| 用途 | 规格及核验 |
| --- | --- |
| 对数轴 | 以 `x_scale`、`y_scale` 分别指定 linear 或 log；`scale` 为 y_scale 的简写，后者优先。数值、轴限、刻度、比较高度与误差端点均以原单位输入，log 使用十进制对数定位。所有上轴值须为正。自动刻度优先整十幂。分类轴及零基线柱使用线性刻度。 |
| 已报告箱线统计 | `kind:"box"` 使用 x_column 分类，每类一行。statistics 指定 whislo、q1、med、q3、whishi 对应的列，依次非递减；`box_meaning` 显示作者对箱与须的定义。可用 outliers_column 指向含 JSON 数组的列，示例为 [18]。类别顺序用 categories。回执含每行原值、列映射、箱和离群点的 SVG ID。 |
| 热图 | `kind:"heatmap"` 使用 x_column、y_column、value_column 三列长表，重复单元报错。categories 规定列从左到右、row_categories 规定行从上到下，默认按首次出现排序。value_label 写明物理量和单位。默认连续色阶使用 viridis 的九个锚色进行 RGB 插值，value_limits 指定共享上下限。缺测须显式用 missing:"gap"，灰格标 NA，记录源行；无原始行的组合行号为 null。legend_at 指定色标左上角。每格记录原值、映射颜色、行号与 SVG ID。 |
| 比较括号 | 散点、折线、柱与箱线图的 annotations 项指定 id、text、source 和 bracket:[x1,x2,y,h]。y 为上沿，端点延伸到 y−h。x 可为数值原坐标、类别名、从 0 开始的分类序号或本图已绘制标记的 SVG ID。并排柱优先用两个 mark ID，程序以其实际柱中心对齐。数据回执的 x_draw 是 SVG 用户单位，供核对；bracket 数值参数使用数据坐标。 |
 
## 局部编辑

用 `inspect` 找到对象 ID 或元素路径。路径从 SVG 根开始，数组存每级元素子节点的零基索引，忽略文本与注释。给了 `id` 时路径从该 ID 继续。逐条执行操作，增删对象后注意后续元素路径可能改变。编辑规格见 [合成样例的改稿](../assets/example-edit.json)。

| 操作 | 参数 | 行为 |
| --- | --- | --- |
| `set_text` | `value` | 修改独立 SVG 文字或 tspan。复杂排版按 tspan 改，保留样式和定位 |
| `set_attr` | `attr, value` | 修改样式、坐标、路径、变换等常见 SVG 属性，null 删除属性 |
| `append_svg` | `value` | 追加一个或多个 SVG 元素，新增 ID 须唯一 |
| `remove` | 目标 | 删除明确指定的对象或图层，需检查箭头、引用和图例 |

每项操作含 `refs`，引用原图/修订材料定位。脚本保留 DOM 对象结构和未编辑元素，另存后 XML 序列化可能改变引号、换行或实体转义。逐项对照修改前后的对象、渲染、重用图层与定义。源和目标 SVG 的 SHA-256、保留/新增/删除 ID 和修改前后值写入编辑回执。

### 多段文字

用 `inspect original.svg` 查看 `text` 与 `tspan` 的实际位置和内容。若 `label-a` 的两个直接元素子节点都是 tspan，以下操作保留第一段及其样式，仅改动第二段。

```json
{"id":"label-a","path":[1],"op":"set_text","value":"新标签","refs":["edit_request"]}
```

真实子节点顺序以 `inspect` 为准，有独立 ID 时可直接指定 tspan ID。整段改写时，把要替换的内容按上下标、局部样式和换行拆到对应的叶子 tspan，对每段执行一次 `set_text`。必须改变分段结构时，先核对现有字号、基线偏移、坐标、引用和变换，再用原生工具编辑该文字对象。重新渲染并与原图并排核对。
