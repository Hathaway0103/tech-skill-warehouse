# 制图规格

规格是 UTF-8 JSON。先用 [合成示例](../assets/example.json) 看完整结构，再按实际数据填写。数字使用浮点解析，显示精度按原数据和图注确定。顺序敏感的内容用数组。

## 图和数据源

| 键 | 含义 |
| --- | --- |
| `version` | 固定为 `1` |
| `size_mm`、`columns` | 页面宽高，单位毫米。多面板按行填充，可指定列数 |
| `title` | 可选，总标题 |
| `style` | `font_family` 为按优先级排列的已安装字体族名。`font_size`、`line_width`、`marker_size`、`spine_width`、`label_size`、`tick_size`、`legend_size` 用 pt。`pad_mm` 为布局外边距，`background` 用颜色值 |
| `export` | `dpi` 默认 300，可指定 36–2400 的整数。`transparent` 为布尔值，`tiff` 增加实际 TIFF 文件。SVG/PDF/PNG 始终导出 |
| `sources` | 以源 ID 为键。每项包含 `path`，相对于规格路径或使用绝对路径。格式为 CSV、TSV 或 XLSX |
| `panels` | 面板数组，按展示顺序列出，每项必须有 `id`、`kind`、`source`。源和面板 ID 用英文字母开头，可含字母、数字、下划线及连字符 |

数据源可选 `header_row`（从 1 开始）、`version`、`origin`、`sha256` 和 `missing`（明确定义为空值的字符串列表）。CSV/TSV 默认 UTF-8，可指定 `encoding` 和 `delimiter`。行号指原始记录开始的物理行。XLSX 需指定 `sheet`，读取 Excel 缓存值。涉及公式时核对公式和缓存，空缓存可能读成空值。含表注、合并表头或多块表的工作簿可先整理成中间表。每条转录记录增加列如 `原件定位`，再设置 `locator_column`，让审计中的每个源单元格同时带原件页、表、行等定位。在 `origin` 记录原件路径或标识、版本或哈希。

`style.preset` 和 `export.preset` 可提供画布、字号、DPI 等默认值。规格中的明确值优先。预设用于起稿，最终参数按具体委托核对。 [样式预设](style_presets.json) · [导出预设](export_presets.json)

## 图型

| `kind` | 映射 |
| --- | --- |
| `line` | `x`、`y` 指列名。默认将 x 解析为数值并按 x 连线。`order:"source"` 按源表顺序，空位置断开，不跨空值连线。给出 `categories` 可按显式类别位置连线 |
| `scatter` | `x`、`y` 指列名，一行一个点。可声明 `categories` 让 x 使用类别位置 |
| `bar` | `x` 是类别列，`y` 是值列，默认同类别并列。建议给出 `categories`，保留原有顺序。每系列、类别最多一行。柱以零为起点 |
| `heatmap` | 长表，每行 `x`、`y` 为列、行标签，`value` 为颜色数值列。用 `categories`、`row_categories` 固定顺序，`value_label` 标明色标含义和单位。默认 `cmap:"viridis"`，比较面板可明确共享 `value_limits` |
| `box` | `x` 为箱体类别列，`statistics` 映射 `whislo`、`q1`、`med`、`q3`、`whishi` 到已报告的列，`box_meaning` 说明定义。每类别一行。额外散点或离群值可按允许的方法单独绘制并关联源记录 |
| `pie` | `x` 为类别列，`y` 为非负分量列，比例从分量总和得到。核对分母是任务定义的总体。用 `colors` 提供足量分类颜色，`startangle` 默认 90° |

- 多组图指定 `group` 为分组列，同时用 `series` 数组给出各项 `value` 和 `label`。可选 `color`、`marker`、`linestyle`、`edgecolor`、`error_color`、`hatch`。未声明的分组会报错。若任务要求子集，用 `filters` 显式给出列及允许值数组，审计会列出被过滤的行。
- `x_axis` / `y_axis` 可指定 `label`、`unit`、`scale`（`linear` / `log`）、`limits`、`ticks`、`tick_labels`、`rotation`。`limits` 必须包含生成的图元和误差范围。类别坐标由序号编码，从 0 开始。原始数值乘 `x_factor`、`y_factor` 或热图的 `value_factor` 后再绘制，图注应写明相应单位。带倍率的轴不要另外写重复倍率。对数轴使用正数原值。
- `error` 必须有 `meaning`（如原件写明的 SD、SEM、95% CI）。设置 `mode:"delta"` 和 `minus`、`plus` 列表示误差幅度，或设置 `mode:"bounds"` 和 `low`、`high` 列表示上下端点。如果只是单列对称误差，`minus` 与 `plus` 指同一列。任一端缺失时保留中心点并记录该行的缺失误差；以 `n` 字段关联样本量列。审计能查到中心点、上下端点、原始误差列和样本量列。
- `annotations` 的每项要有 `id`、`text`、`source`。提供 `xy:[x,y]`，并可用 `coords:"axes fraction"` 采用面板相对坐标；`offset_pt` 为文字的 pt 偏移。显著性比较括号用 `bracket:[x1,x2,y,h]` 指定两端、基线高度和端点向下的长度，文字默认居于括号中点。柱间比较的坐标请用实际出图审计里的 `x_draw`。所有显著性符号、比较范围及 n 值按现有结果标注。
- 可选 `title`、`letter`、`grid`、`legend`（`loc`、`show`、`columns`、`frame`）；并列柱可用 `group_width`。同图系列优先用颜色和形状或线型共同编码。布局根据实际导出检查。

## 样式补丁和指定对象编辑

- `restyle` 接收 [样式补丁](../assets/example-restyle.json)。可调整顶层 `size_mm`、`columns`、`style`、`export`，通过 `panels` 对象按原面板 ID 调整 `legend`、`grid`、`letter`、`x_rotation`、`y_rotation` 和各系列样式。系列序号从 1 开始。记录修改前后值和 `reason`；输入规格、原 SVG 或数据映射的校验失败会终止修订。
- `edit-svg` 接收 [对象编辑规格](../assets/example-svg-edit.json)。以 ID 找到元素，再用可选 `child` 数组定位其子元素。每层索引从 0 开始，仅计元素节点。无 ID 时可用空 `id` 从 SVG 根开始，先检查子元素的真实路径。文字修改目标是叶级 `text` 或 `tspan` 并提供 `source`。可调整 `fill`、`stroke`、`stroke-width`、`stroke-dasharray`、透明度和字体的呈现值。保留 SVG 结构，记录原值、目标、新值和依据。复杂 CSS、对象几何或图层搬移请在原生编辑器执行并记录实际变化。
- 更新数据、量级或语义时，从经核实的原始数据或变更依据重建版本。对照新旧图元和来源，以变更清单说明数值、映射或标注的变化。
