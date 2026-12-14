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

- `regions` 和 `nodes` 的项用 `id, x, y, w, h, refs`。可加 `label, size, shape, radius, fill, stroke, line_width, dash`。形状用 `rect` 或 `ellipse`。用 `parent` 指向包含区域的 ID，校验边界。标签按显式换行布置。节点可带 `symbol` 和用于证据的 `details`。用 `geometry` 定制通道、装置或局部结构，其项有 `id, refs, tag, attrs`，形状支持 path、polygon、polyline、line、circle、ellipse、rect，可指定 `fill, stroke, line_width, layer`。图层为 regions、entities 或 annotations。
- `edges` 用 `id, from, to, kind, refs`。端点必须是 nodes 中的稳定 ID。一般移动/时序用 `flow`，促进/激活用 `activate`，抑制用 `inhibit`（T 形端），虚线开口端用 `inferred`，双向用 `reversible`，无端点符号用 `association`。需要区分同形箭头时使用关系标签或图例。可用 `label, label_at, size, line_width, dash`。折线用 `via: [[x,y],...]`。默认边界吸附在节点上，可用 `start, end` 显式指定。跨区室通路应同时核对两端和跨越的边界。
- `labels` 用 `id, label, x, y, refs`。坐标以文案基线为准，可选 `size, anchor, bold, fill`。子图标题、图例或比例尺由案例需求决定。比例未知时可标明示意图，比例尺需由真实尺度计算或从原图忠实保留。长标签检查文字边界，图形过密时显式调整布局。
- `workflow --figure-spec` 产生的 `edges.semantic` 和 `legends` 共用[流程语义](workflow.md)中的线型与配色。修改 `nodes` 的坐标时同时复查显式的 `edges.start, end, via` 及关联的标签位置。若主要是调整网格，直接编辑原始 `workflow` 规格可重新计算端点。

## 数据图

`charts` 支持数值或分类 x 轴的散点和折线，以及分类 x 轴的分组柱。每个图包含 `id, kind, file, x, y, w, h, x_column, x_label, y_label, series, refs`。`kind` 为 `scatter`、`line` 或 `bar`。表路径相对于规格文件，也可用绝对路径。默认 CSV UTF-8，TSV 按扩展名判断，可用 `encoding` 与单字符 `delimiter`。列名区分大小写。

- 每个 `series` 用 `id, label, column` 绑定原始列，可覆盖 `refs, color, marker, dash`。可用标记 circle、square、diamond、triangle、cross、ring。长表的 `group_column` 要为每个序列声明 `group`，颜色/图例项由同一份配置驱动。观察到的分类与声明的分类必须一致。
- `x_kind` 默认 `numeric`。分类按首次出现顺序，可用 `categories` 修改该顺序。数值轴可用 `x_domain, y_domain, x_ticks, y_ticks`，显式范围必须覆盖全部数据。柱状图包含零基线。若原图使用对数轴、误差条、断轴、复杂统计注记或步骤连线，使用明确的来源值通过原生绘图或扩展程序表达，记录相应映射。
- `missing: "gap"` 明确允许空值或 `missing_values` 声明的缺失标记，折线在缺失点断开。默认遇到空值即报错。折线按 x 排序，柱和线禁止同系列同 x 重复。默认刻度和图例可重排，建议指定 `legend_at: [x,y]`，也可用 `legend_step, y_label_offset`。各系列的数据记录含 CSV 行号、原始值、数值、列名及对应图形 ID。

## 局部编辑

编辑规格为含 `sources`、`operations` 的对象。可选 `source_svg` 是绝对路径或相对规格的原 SVG 路径。目录式 fullcase 每件改稿使用此字段。单件也可用命令行传原图，两者并用必须指向同一文件。`input_sha256` 可填 inspect 所得的 sha256 串以拒绝过期版本。

回执的 `resolved_path` 记录操作当时从根计数的位置。对保留 ID，`changed_subtrees` 列出 XML 子树变动的对象及有 ID 的祖先，`unchanged_subtrees` 列出子树相同的对象。继承样式和外部定义可能影响外观，仍应对照渲染。无实际变更或产生新的悬空本地 href、url(#id) 引用时拒绝生成。原有损坏、复杂 CSS 和数据语义须另查。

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

## 证据检查范围

对象可用 `note` 说明原位与细节的对应。边的 `details` 可记录条件或支持范围，回执 `route` 列出端点与折点。线段穿过第三节点外接矩形、超出画布或引用定位是常见笼统短语时给出警告。椭圆按外接框近似，不能据此判断科学含义。工作流的节点与边用 [对应规格](workflow.md) 的参数字段。
