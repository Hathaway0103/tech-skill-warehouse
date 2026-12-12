# 页级规格

完整可执行的输入见 [60 秒跨学科版](../assets/short.json)和 [120 秒评审版](../assets/review.json)。JSON 的路径基于计划所在目录解析，接受绝对路径。坐标从左上角度量，幻灯片用英寸，PDF 裁切用 pt。

| 层级 | 字段与含义 |
|---|---|
| 整稿 | `case_id` 为原始标识，`slides` 为有序页面。`audience`、`slide_count` 对应任务约束，`briefing` 定义听众策略与计时 |
| 版本起点 | `template` 使用模板的画幅、主题、母版和版式，新页替换模板示例页。`starting_deck` 按原稿页对象改写，可用 CLI 参数传入。两者择一。可用 `base_sha256` 锁定输入文件 |
| 来源 | `sources` 以自选短键映射 `file` 和非空的 `locator`。定位须足够找回原证据，例如 PDF 实际页序、印刷页码、Fig. 3b、条件与单位，或表名、行列。可加 `excerpt`、版本及已知 `sha256` |
| 页 | 新页使用 `master`（默认 0）和 `layout`，两者均从 0 起。保留页用 `existing` 指向从 1 起的旧页号。每页提供 `role`、`claim`、`refs` 及 `notes`。原页已有备注且无需修改时可省略 notes。选填 `reason` 和 `uncertainty` |
| 位置 | 新对象 `objects` 中每项用 `slot`（实际页的占位符 idx，沿用母版几何）或 `box:[x,y,w,h]`。文本可写入带文本框的槽位。图表、表格和图片使用空白形状占位符时保留其标识和图层位置。已填文字、图片或图表的槽位请用对象 ID 定点编辑，或在检查过的空白区域使用 `box`。给 `name` 可使对象在选择窗格可辨识 |
| 证据绑定 | 对象与编辑项可用 `refs` 细化页级来源。保留的旧图、旧表及数字可用 `links:[{"id":3,"refs":["data"],"detail":"…"}]` 关联。证据文件保存对象 ID，图表另存行列与源数据哈希 |

**建页对象。** 普通文本用 `kind:"text"`、`text`。行间用换行。省略文字样式时使用模板继承；可按任务给定 `font`、`pt`、`bold`、六位十六进制 `color`。重要公式、上下标及有多种样式的原对象优先在原稿上定点修改。生成特殊公式时采用原生 Office 数学对象，重新打开确认可编辑性。

- `kind:"chart"` 从本地 UTF-8 CSV 读取 `category` 和 `series` 指定的列。`chart` 支持 `column`、`bar`、`line`；`unit` 为值轴标题，`number_format` 指定显示精度，`chart_style` 为原生样式号。类别轴等间隔；连续且间距不等的定量横轴需使用原生 XY 图或引用原图。误差棒、对数轴等应按科研材料用适配工具显式设置。
- `kind:"table"` 使用 `csv` 和有序的 `columns` 数组生成可编辑表格，保留原始字符串精度，可设置文字样式。两种数据对象均可用 `delimiter` 指定分隔符。插入后核对实际表高、表头、图例与每列单位。
- `kind:"picture"` 使用 `file` 指向本地 PNG/JPEG 等受支持图片；也可指向原论文 PDF，并用从 1 起的 `pdf_page` 和可选的 `clip_pt:[x0,y0,x1,y1]` 选取图区。PDF 裁图按 180 dpi 栅格化，独立图片按比例完整放入指定区域。图题、图号和来源作为单独的可编辑文本对象放置。在证据中明确引用的是原面板。

**修订操作。** 按 `slides` 中的顺序输出。每个旧页号应恰好出现一次，明确移除的页列入整稿的 `drop` 数组。可在旧页和新页之间任意重排。多轮修改时用 `inspect` 重新获取当前版对象与文字。用 `base_sha256` 锁定编辑目标。

- `replace_run` 必填 `id`、`run:[段落索引,run索引]`、`before` 和 `after`。索引从 0 起，旧文字必须完整匹配。编辑表格中的文字另给 `cell:[行,列]`。保留该 run 原有的样式、链接与相邻对象。
- `replace_chart` 必填形状 `id` 和与建图相同的 CSV 系列绑定。替换单绘图区分类图的内部数据及工作簿；单位有变化时传新 `unit`，同时校对标题、图注、坐标格式与量纲。
- `replace_picture` 使用形状 `id` 和 `file`；同纵横比图片沿用原有位置及裁切框。纵横比改变时重新规划图框，回看原始面板边缘和图例。

**边界。** 脚本处理标准 .pptx 和顶层原生对象，不能自动将整页截图拆成可编辑图元。组内对象、公式、动画、链接文件、跨母版迁移、复杂图表及特殊模板页脚，需要根据案例用 Office 或 OOXML 针对性处理。只收到位图、旧式 .ppt 或 .potx 时，保留原件，在工作副本中转换并标明可编辑范围。根据任务保留固定样板图形时，先 inspect 起始稿并沿用现有对象。

## 讲述与证据取舍字段

| 位置 | 字段 |
|---|---|
| `briefing` | `goal` 为听众听完可回答的问题，`prior_knowledge` 为先验，`priority` 为最关心的证据。`duration_seconds` 为总时限，`qa_inside_seconds` 为计入时限的问答，`reserve_seconds` 为缓冲。时长用整数秒 |
| `slides[].delivery` | `kind` 可取 `spoken`（默认）、`backup`、`silent`。`seconds` 为计划讲述时间，后两类填 0。`visual_seconds` 计入页时长，用于单独留给静默读图或演示的时间。出页过渡写 `transition`，计入口述。`strength` 和 `scope` 给出证据类型、强度及适用范围 |
| `slides[].notes` | 台上口述的文字，随 `transition` 一同写入 PPTX 备注和讲者手册。备答页与静默页写调用说明。公式和缩写按实际口播方式展开，以便校准时间 |
| `briefing.decisions[]` | `content`、`reason`、`refs` 记录一项有意义的取舍。`placement` 为 `main`、`notes`、`backup` 或 `omit`，前三类给 1 起始的最终 `page` |
| `briefing.questions[]` | `question`、`answer`、`scope`、来源 `refs` 以及可回看的最终 `pages`。答案依赖尚缺证据时，用已读材料定位可回答的部分并指出缺口 |

时长估算按汉字和空格分隔语言计数，默认每分钟 220 汉字和 130 词。可用 `han_per_minute`、`words_per_minute` 按讲者或语言校准。复杂数字、公式、读图和现场操作的时间优先根据演练填入 `delivery.rehearsed_seconds`，其中包含过渡与停顿。超过总预算时检查失败。单页估算或实测超过页预算时返回提示和退出码 2，调整讲稿或时段后复查。

## 导航页

`page_type` 默认是 `content`。模板要求封面、目录或章节过渡时，分别用 `cover`、`agenda` 或 `divider`。用模板槽位填写材料给出的标题、作者和栏目。纯导航页可省略 `claim`、`refs`、`strength` 和 `scope`。添加科研论断时填写这些字段。静默翻页用 `delivery: {"kind":"silent","seconds":0}`。讲话时使用 `spoken`、讲稿和实际预算。备答页仍使用 `delivery.kind:"backup"`，科研内容和证据按正页记录。

## 数值绑定

在 `slides[].numeric_checks[]` 记录要复算的数字。用 `field` 选择 `claim`、`notes`、`transition`、`objects.N` 或 `edits.N`。后两项的 N 是原列表中从 1 开始的序号。用 `span` 写字段中唯一出现的片段，其中包含一个完整数字。数字出现在多个字段时逐一绑定，便于发现标题与讲稿之间的差异。例中核对“4 分钟”。

```json
{
  "field": "objects.1", "span": "4 分钟", "unit": "分钟", "op": "difference",
  "cells": [
    {"ref":"median", "row":1, "column":"原队列日"},
    {"ref":"median", "row":1, "column":"取号分流日"}
  ]
}
```

`ref` 必须在该字段的对象或页级 `refs` 中，且指向实际 CSV。源记录填写 `unit` 和材料定位，可选 `delimiter`。CSV 数据行从 1 起数，表头除外，`column` 为列名。操作支持原值 `value`、第一格减第二格 `difference`、绝对差 `absolute_difference` 和相对于第二格的 `percent_change`。百分比值用百分数数值和 `%` 单位。需要舍入时用 `places` 明确小数位数。

对图号、页号或分位数名称中的数字，可用 `{"field":"claim","span":"第 90 百分位","label":"分位数指标名称"}` 记录其用途。未绑定的阿拉伯数字列为 `review`。PDF、既有幻灯片中保留的文字、图像、图表、口头数字、复合量纲和推断范围仍需逐项回看。CSV 复算只覆盖声明的行列及操作，复核时还要确认行列代表正确的指标、条件和单位。
