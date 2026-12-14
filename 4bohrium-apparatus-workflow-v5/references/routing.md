# 选命令和局部放大

按每件交付判断。先确认原件的角色，再问其余三问。遇到多种要求时保留全部面板。

1. **要求在已有图稿上改动吗？** 是则优先在原生格式中改副本。SVG 用 `inspect` 和 `edit`，含数据表、通路或局部放大也一样。修改范围外的对象保留原结构，逐项对照前后预览。源文件缺失时列出受限部分。指定参考图仅用于重新绘制时才进入以下分支。
2. **需要激活、抑制、可逆交换、区室归属或自由结构吗？** 用 `build` 的 nodes、edges、regions 和 parent。图形上下游按原文判定，包含关系不画成因果边。
3. **需保留端口、流向、流程编号或回退吗？** 用 `workflow` 的 components、connections。自动推算槽位、绘图锚点、正交线和对应图例。需要自由节点和生物关系时，先用 `workflow --figure-spec` 展开，加入 nodes、edges 后用 `build`。显式连线的坐标需随节点调整。
4. **需要从真实表格作图吗？** 纯表格用 `build`。混排在所选新图规格上添加 charts 和足够大的 view。给每个面板独立来源，保留原表、单位和行列索引。只要求展示一个给定条件值时用有证据的标签。

| 语义 | 字段与端点 |
| --- | --- |
| 物流、回流、信号、供能、装配、步骤、反馈 | `connections[].semantic` 依次为 material、return、signal、power、assembly、sequence、feedback。装配无箭头，其他有箭头 |
| 激活、一般传递、抑制、可逆、推断、关联 | `edges[].kind` 依次为 activate、flow、inhibit、reversible、inferred、association。对应实心箭头、实心箭头、T 端、双开端、虚线开端、无端点 |
| 区室与局部结构 | regions、geometry。仅 build 中的 nodes 用 parent 表示所属区域。未知关系进 uncertainties |

## 编辑

`edit` 接受含 `sources` 和 `operations` 的对象。只给操作数组会报错。按 `inspect` 的绝对 path 或对象 id 加相对 path 定位。对分组文字用 `set_text` 改叶子 text 或 tspan。用 `set_attr` 改样式或路径，箭头与线段分离时同步更新，不能只改颜色。用 `append_svg` 补独立对象。改变引用或共用定义前查清所有使用处。用 [编辑操作](figure-model.md#局部编辑) 对照属性和回执。

## 局部放大与细节面板

- 先确认是否要求放大或接口是否难辨。用 geometry 的 rect 或 circle 框出主图原位，以无箭头 line 或 polyline 引到空白区的 regions 面板。引线避开流程和图例，不能暗示新增物流。
- 细节用独立 ID 与 refs，写 `note` 指回主图对象、接口和原面板。重复展示同一实例不能重复计数。尺度未知写“示意，非按比例”，不推定倍率、尺寸、内部构造或比例尺。
- [可运行合成例](../assets/demo-detail.json) 的 `focus` 和 `leader` 对应 `test-mount`，装配与数据系列各有来源。编辑原图时把上述图元放入副本新增组，无需重画主图。
- `build` 默认从节点边界连直线，遇遮挡用 via 绕行，垂直线的文字用 label_at 侧移。图例、标题、条件、注释也要留白。viewBox 与物理宽高比一致，改宽度后按最终版面核对文字大小。
