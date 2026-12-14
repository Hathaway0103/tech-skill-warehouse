# 装置与路线规格

读取本页后参照 [装置例](../assets/demo-apparatus.json) 和 [路线例](../assets/demo-roadmap.json)。两例均为合成输入，依据是 [demo-source.txt](../assets/demo-source.txt)。

按[装置、工艺和路线核对表](apparatus-workflow-evidence.md)把材料整理成带原文定位的事实清单。

## 最小规格

先用最小规格核对拓扑和证据，确认事实后再用完整规格精修版面。必填项为 `title`、`sources`、`components`，每个部件的 `id`、`label`、`refs`，每条连接的 `id`、`from`、`to`、`semantic`、`refs`。图中每条边均由输入声明。

| 可省略的几何字段 | 自动版面 |
| --- | --- |
| 部件的 `slot` | 依据 `sequence` 和 `material` 将主流程从左向右排在各列。同列按输入顺序向下放置。有装配、信号或供能关系的支路部件靠近对应部件。缺少主流程时按输入顺序从左到右、从上到下填槽。保留显式槽位。默认 `node_size [172,68]`，`gap [92,76]`。 |
| 部件的 `ports` | `from`、`to` 可各自直接写部件 ID。默认从右侧出、左侧入，单锚点居中（`fraction 0.5`）。分支或汇合的同侧锚点分开。向后回流和反馈可从上侧绕行，同列的装配、信号或供能支路可用上下侧锚点。自动锚点只表示绘图坐标。明确给出 `[部件ID,端口ID]` 时仍需声明该端口及证据。 |
| 连接的 `via` | 空旷处保留相向端点的直线或折线，需要时沿节点外围正交绕行。显式给出 `via` 时采用指定折点并校验。 |

装置图示例来自同目录合成材料 `demo-source.txt` 的 A1。

```json
{
  "title": "Water feed",
  "sources": {"a1": {"file": "demo-source.txt", "locator": "Apparatus A1"}},
  "components": [
    {"id": "reservoir", "label": "Reservoir", "refs": ["a1"]},
    {"id": "pump", "label": "Pump", "refs": ["a1"]},
    {"id": "filter", "label": "Filter", "refs": ["a1"]}
  ],
  "connections": [
    {"id": "feed", "from": "reservoir", "to": "pump", "semantic": "material", "refs": ["a1"]},
    {"id": "discharge", "from": "pump", "to": "filter", "semantic": "material", "refs": ["a1"]}
  ]
}
```

路线图示例只取同目录合成材料 R1–R3 的校准主线。完整图见 [demo-roadmap.json](../assets/demo-roadmap.json)。

```json
{
  "title": "Calibration route",
  "sources": {"r1": {"file": "demo-source.txt", "locator": "Workflow R1"}, "r2": {"file": "demo-source.txt", "locator": "Workflow R2"}, "r3": {"file": "demo-source.txt", "locator": "Workflow R3"}},
  "components": [
    {"id": "prepare", "label": "Prepare bench", "refs": ["r1"]},
    {"id": "calibrate", "label": "Verify\ncalibration", "refs": ["r2"]},
    {"id": "review", "label": "Check\nacceptance", "refs": ["r3"]},
    {"id": "archive", "label": "Archive logs", "refs": ["r3"]}
  ],
  "connections": [
    {"id": "prepare-calibrate", "from": "prepare", "to": "calibrate", "semantic": "sequence", "refs": ["r1", "r2"]},
    {"id": "calibrate-review", "from": "calibrate", "to": "review", "semantic": "sequence", "refs": ["r2"]},
    {"id": "review-archive", "from": "review", "to": "archive", "semantic": "sequence", "refs": ["r3"]}
  ]
}
```

## JSON 入口

`title`、`sources` 和 `components` 为必填。`sources` 中每个来源包含 `file` 和 `locator`，可加 `version`、`sha256`、`doi`。`components`、端口和连接均填写 `refs`，引用已声明的来源 ID。`version`、`uncertainties`、`font` 和 `width_mm` 会写入或用于生成结果。`language` 为 `zh` 或 `en`，控制图例文字。默认 `en`。`caption` 可加简短的示意图说明或示例标识，科研说明和定量信息通过带证据的标签表达。

- `components` 中各项用 `id`、`label` 和 `refs`，可指定 `slot: [列, 行]`。坐标从 `[0,0]` 开始。可用 `\n` 换行。`step` 是原编号，允许 `1` 或 `"2a"`，有值时显示在标签首行。可选 `symbol` 值为 `vessel`、`pump`、`valve`、`sensor`、`filter`、`controller`、`sample`。图标表示功能，真实几何优先采用图稿规格的原生矢量图元。`fill` 和 `stroke` 可按实际分组覆盖。`phase`、`parameters` 进入证据表。题面要求在图上显示时写入标签或增加注释。
- `ports` 以端口 ID 为键，每个端口含 `side` 和 `refs`。`L`、`R`、`T`、`B` 对应左、右、上、下。`fraction` 从左到右或从上到下，默认 `0.5`，支持 `0.1` 到 `0.9`。用 `label` 显示需要展示的实际接口名称。注意同一部件不能有重合锚点。步骤节点也可使用端口作为布局锚点，锚点侧向和坐标不代表科学信息。
- `connections` 中各项用 `id`、`from`、`to`、`semantic` 和 `refs`。语义支持 `material`（物料）、`return`（回流）、`signal`、`power`、`assembly`（无向装配）、`sequence`（主流程，检查循环及整数阶段编号逆序）、`feedback`（有依据的返回）。使用 `label` 显示条件、介质或必要数值，`condition`、`parameters` 保留到证据。实际出现的连线类型生成同色同线型图例。
- 精修路由可用 `via: [[x,y], ...]` 显式给出折点，首末段沿指定锚点的外法线，所有段须为正交线。`[0,0]` 槽位左上角固定为 `[48,108]`，默认格距为 `[264,144]`。可用 `label_at` 设置连线标签的中心基线。装置组框、跨面板布局、正式符号及比例尺，可在 `--figure-spec` 产出的规格中按[图稿规格](figure-model.md)调整，再用 `build` 渲染。

## 校验边界

`--figure-spec` 会把 charts 的表路径调整到相对展开规格的位置，便于在不同工作子目录重绘。跨磁盘时可能为绝对路径。转交前复制获准使用的表格并更新相对路径。

混排可在原 workflow 中添加 `view:[宽,高]`、`height_mm`、`background`、`regions`、`geometry`、`labels` 和 `charts`，语义同[图稿规格](figure-model.md)。坐标均相对同一画布，主图、图例位置保持原值，新增标签追加。先按默认布局确定尺寸，再扩展 view 为面板留白，不能裁掉原布局。直接加入 nodes、edges 或 legends 会报错，请用 `--figure-spec` 展开后再用 build。参见[合成放大与数据示例](../assets/demo-detail.json)。

脚本拒绝未知证据、未知端口、重复节点/锚点、无效路由和矛盾的主顺序；报告穿过节点的线、开放区间相交以及可能溢出的文字。重画有歧义的交点，真实汇合应使用有明确证据的节点或独立符号。圆角、文字宽度、特殊符号、相邻线段及端点还需要看实图检查。图的布局由输入规格决定，源文抽取、实体消歧和证据判断由 Agent 据材料完成。
