# 图稿规格与索引

JSON 为 UTF-8。参考 [合成样例](../assets/example.json)。所有坐标在 SVG viewBox 用户单位中，原点位于左上，x 向右、y 向下。每个科学对象用唯一英文 ID，允许数字、点、下划线和连字符，首字符为字母或下划线。对象的 `refs` 指向 `sources`。科学对象的定位应细到原文页码、图号、段落、表格行列或已有图稿里的对象。纯排版元素可以显式标为 `decorative: true`。

## 公共字段

| 字段 | 用途 |
| --- | --- |
| `title, version` | 内部图名与图稿版本 |
| `view: [w,h]` | 画布坐标，默认 1000 × 620 |
| `width_mm, height_mm` | 物理尺寸，默认宽 180 mm，高按比例。显式指定时保持与画布相同宽高比 |
| `font, background` | 字体族与底色。默认 DejaVu Sans、白色。可用 `transparent` |
| `sources` | 来源 ID 映射，值包含 `file, locator`，可补充 DOI、原始版本、输入文件哈希、摘录或核对事项 |
| `uncertainties` | 冲突、证据缺失、未核对事项及其影响 |

## 结构、关系和标注

- `regions` 和 `nodes` 的项用 `id, x, y, w, h, refs`。可加 `label, size, shape, radius, fill, stroke, line_width, dash`。形状用 `rect`、`ellipse`、`diamond`、`hexagon`、`double`（双线框，用于复合物或膜结构）或 `plain`（直角矩形）。标签支持 `{i}` 斜体、`{b}` 粗体、`{sup}` 上标、`{sub}` 下标。用 `parent` 指向包含区域的 ID，校验边界。标签按显式换行布置。用 `geometry` 定制通道、装置或局部结构，其项有 `id, refs, tag, attrs`，形状支持 path、polygon、polyline、line、circle、ellipse、rect，可指定 `fill, stroke, line_width, layer`。图层为 regions、entities 或 annotations。
- `edges` 用 `id, from, to, kind, refs`。端点必须是 nodes 中的稳定 ID。一般移动/时序用 `flow`，促进/激活用 `activate`，抑制用 `inhibit`（T 形端），虚线开口端用 `inferred`，双向用 `reversible`，无端点符号用 `association`。需要区分同形箭头时使用关系标签或图例。可用 `label, label_at, size, line_width, dash`。折线用 `via: [[x,y],...]`。默认边界吸附在节点上，可用 `start, end` 显式指定。跨区室通路应同时核对两端和跨越的边界。
- `labels` 用 `id, label, x, y, refs`。坐标以文案基线为准，可选 `size, anchor, bold, fill`。子图标题、图例或比例尺由案例需求决定。比例未知时可标明示意图，比例尺需由真实尺度计算或从原图忠实保留。长标签检查文字边界，图形过密时显式调整布局。

## 数据图

`charts` 支持数值或分类 x 轴的散点和折线，以及分类 x 轴的分组柱。每个图包含 `id, kind, file, x, y, w, h, x_column, x_label, y_label, series, refs`。`kind` 为 `scatter`、`line` 或 `bar`。表路径相对于规格文件，也可用绝对路径。默认 CSV UTF-8，TSV 按扩展名判断，可用 `encoding` 与单字符 `delimiter`。列名区分大小写。

- 每个 `series` 用 `id, label, column` 绑定原始列，可覆盖 `refs, color, marker, dash`。可用标记 circle、square、diamond、triangle、cross、ring。长表的 `group_column` 要为每个序列声明 `group`，颜色/图例项由同一份配置驱动。观察到的分类与声明的分类必须一致。
- `x_kind` 默认 `numeric`。分类按首次出现顺序，可用 `categories` 修改该顺序。数值轴可用 `x_domain, y_domain, x_ticks, y_ticks`，显式范围必须覆盖全部数据。柱状图包含零基线。若原图使用对数轴、断轴、复杂统计注记或步骤连线，使用明确的来源值通过原生绘图或扩展程序表达，记录相应映射。
- `missing: "gap"` 明确允许空值或 `missing_values` 声明的缺失标记，折线在缺失点断开。默认遇到空值即报错。折线按 x 排序，柱和线禁止同系列同 x 重复。默认刻度和图例可重排，建议指定 `legend_at: [x,y]`，也可用 `legend_step, y_label_offset`。各系列的数据记录含 CSV 行号、原始值、数值、列名及对应图形 ID。

## 局部编辑

用 `inspect` 找到对象 ID 或元素路径。路径从 SVG 根开始，数组存每级元素子节点的零基索引，忽略文本与注释。给了 `id` 时路径从该 ID 继续。逐条执行操作，增删对象后注意后续元素路径可能改变。编辑规格见 [合成样例的改稿](../assets/example-edit.json)。

| 操作 | 参数 | 行为 |
| --- | --- | --- |
| `set_text` | `value` | 修改独立 SVG 文字或 tspan。复杂排版按 tspan 改，保留样式和定位 |
| `set_attr` | `attr, value` | 修改样式、坐标、路径、变换等常见 SVG 属性，null 删除属性 |
| `append_svg` | `value` | 追加一个或多个 SVG 元素，新增 ID 须唯一 |
| `remove` | 目标 | 删除明确指定的对象或图层，需检查箭头、引用和图例 |

每项操作含 `refs`，引用原图/修订材料定位。脚本保留 DOM 对象结构和未编辑元素，另存后 XML 序列化可能改变引号、换行或实体转义。逐项对照修改前后的对象、渲染、重用图层与定义。源和目标 SVG 的 SHA-256、保留/新增/删除 ID 和修改前后值写入编辑回执。

## 已报告的误差区间与比较

bar、line 和 scatter 的每个 series 可以有 error。对上下界列使用 `{"mode":"bounds","low":"lower","high":"upper","meaning":"95% CI"}`。对幅度列使用 `{"mode":"delta","minus":"sd","plus":"sd","meaning":"SD"}`，非对称幅度分别填两列。缺少一端时保留中心点并记录缺失；显式轴域应包括完整区间。图例显示 meaning，data_mapping 保留原始数值、列名、行号、界限和数据点的 SVG ID。

charts 每项的 comparisons 是数组，示例中两个系列按 ID 定位。分类 x 使用源表字符串，数值 x 使用 JSON 数字。相同 x 的分组柱自动连接到实际柱心。可用以下配置从实际单元格读取标注。也可将 cell 替换为来源明确的 label，并通过 refs 给出原文定位。程序逐字引用标签，按输入顺序分别安排比较括号，没有标注的组别保持空白。每个系列还需按公共字段显式声明 label。
```json
{"id":"comp15","left":{"series":"light","x":"15"},"right":{"series":"shaded","x":"15"},"refs":["table"],"cell":{"source":"table","where":{"time_min":"15","condition":"shaded"},"column":"reported_comparison"}}
```
源表改变时重新生成规格对应的图稿。相同位置的重叠散点/折线标注须用单独标注位置；图内对比需唯一识别两个已绘点。标注区使用绘图区的上部留白，为图例的区间定义和坐标刻度预留宽度。

原图补丁的可选 source_sha256 绑定 inspect 给出的原始 SVG 哈希。set_text 和 set_attr 可提供 expect_before，与原文字或属性不符时终止。受影响源文件仍保留在原路径。
