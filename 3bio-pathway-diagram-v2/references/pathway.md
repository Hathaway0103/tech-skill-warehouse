# 通路规格

pathway 命令在公共图稿规格上增加下列字段。坐标与尺寸按 view 的同一单位指定；默认按显式坐标排版。源文件路径相对 JSON 所在目录解析，也可用绝对路径。来源必须指向可读取的本地原件，locator 采用原文页码、面板或源表单元格。程序记录文件 SHA-256，提供 sha256 时会比对。哈希验证版本，证据是否支持科学陈述由 Agent 核读。

- nodes 每项填写 entity_type 和 label，例如蛋白、基因、复合物。可附 species、canonical_id、aliases、state。没有依据的标识留空。parent 指定节点完全位于其中的区室。membrane 指向一个矩形膜带，程序沿短轴检查节点是否横跨膜带两侧。弯曲膜或不规则边界可用自定义 SVG 几何和原图核对。
- edges 每项填写 from、to、relation、refs。作用枚举见下表。label 可用原材料语言提供更具体的动作与条件。certainty 取 reported 或 proposed，默认 reported，指材料中报告的关系。它不等同于直接作用或已独立验证。反馈是拓扑属性，填写实际作用并用 via 绕回目标。给自己连边时提供至少两个不同折点。
- legend.at 是第一个图例样条的起点。row_height 默认 32；proposed_suffix 可指定为“（推测）”。实际关系与图例共用端点绘制函数，关系、动词、线宽和证据状态相同的边共用一项。留足图例文字宽度，按输出语言检查拥挤情况。图例占用 legend-rel- 前缀及 layer-relationship-legend。
- charts 从实际 CSV/TSV 列绘制。需要把测量值叠加到通路时，在规格中填写下文的 encodings。

| relation | 图示与用法 |
| --- | --- |
| activate、inhibit | 分别用实心箭头和 T 端 |
| bind、associate | 无向线，动词区分物理结合与关联 |
| phosphorylate、ubiquitinate、modify | 目标端圆标分别写 P、Ub、M，动词可补充来源证实的位点 |
| recruit、transport | 招募用 R 圆标，转运用开口箭头。转运两端分别画出起止位置的实例 |
| substrate、product、catalyze | 底物连入 process 节点，产物箭头从 process 指出，催化者以空心圆连入 process |
| flow、reversible | 定向流动或双向过程。可逆性须有来源 |

evidence.json 包含 sources、entities、relationships、elements、legend、data_mapping 和 uncertainties。elements 以对象 ID 索引两端、来源等信息，relationships 按相同 ID 补充作用与证据状态。仅有边清单不能证明生物学结论。复核时由 SVG 的对象 ID 反查陈述、原文位置和条件。

## 实体和反应检查

在区域图的节点上，allowed_regions 可列出原文明确支持的区室 ID，程序将其与 parent 或 membrane 对照。实体 refs 同时指向定位证据。缺少定位证据时省略该限制。转运两端共享 canonical_id 和 species，分别设置起止位置。身份或物种明确冲突时程序报错，身份或定位信息不足时警告。基因与蛋白重名、别名重合或跨类型共用标准标识会触发复核提示。基因可填物种对应来源确认的 official_symbol，用于与实际标签对照大小写及旧名。complex、family 的 members 引用其他图中实体 ID。多底物反应共用一个 entity_type 为 process 的过程节点，每个底物、催化者、产物各占一条有来源的边。作用圆标是本工具图例约定。

## 将源表映射到图元

assets/example.json 的 encodings 展示完整配置。每条规则指定唯一 id、source（已登记的本地 UTF-8 CSV/TSV）、column（数值列）、join（图元字段到源表字段的映射）、targets（对象 ID 列表，默认所有该类图元）、title（含单位）、legend_at（图例坐标）、min 和升序 bins。可用多列 join 区分物种、状态、时间点。表内连接键需唯一。每个 bin 指定 max 和 style，图例由程序生成数值区间，首档包含下界，各档包含上界。可用 label 追加文字分类。阈值的来源与适用条件写入 source 的 locator 或备注。

| channel | style 的含义 |
| --- | --- |
| fill | 节点填色，推荐六位十六进制颜色 |
| edge_width | 边的线宽，单位为画布单位 |
| node_size | 乘以 base_size 得到节点与图例样条的实际边长或直径，保持节点中心；适用于等宽高节点 |

同一图元可以绑定不同通道。生成顺序为读表、连接、计算视觉属性、按新几何校验区室和布线、生成图例、回读 SVG 核对图元。记录在 evidence.json 的 data_mapping 中，包括源行、连接键、原始值、档位和样条 ID。重复连接、表头错误、数值越界、选中对象缺测会报错。部分对象缺测时可把 targets 限于实际有值的 ID，为未测对象添加有依据的缺测图例并记录 uncertainties。规则支持阈值分档；连续渐变色标需要专门的绘制和核对。

正式运行可在 check-result 命令末尾附加 --svg /app/output/figure.svg --evidence /app/output/evidence.json，复核生成后图元、分档区间与图例。修订数值映射时，从修改后的源表重绘并更新证据记录。

实体回执同时记录原始 entity_type 和 normalized_type。miRNA、lncRNA 和 mRNA 各自归一。单写 ligand、enzyme 等功能角色时，或类型词无法识别时，normalized_type 为 null，warnings 列出对象、原始词及需要复核的类型检查。有原文依据时可将明确的分子类别写入 entity_type，把功能角色写入标签或备注。

回查视觉编码时按 SVG 的 body、swatch 和 shaft 角色定位节点主体、图例样条和边线。旧版图稿可按组内唯一匹配的形状复核。候选形状有歧义时会报告对象 ID。

## 仅声明拓扑的新绘方式

顶层指定 `"layout":"auto"`。regions 按图面从上至下声明，节点用 parent 指定所属区室，跨膜节点用 membrane 指定膜带。节点和区室可省略 x、y、w、h，边可省略 via，legend 和 view 可省略。区域仅表示来源支持的定位，空 regions 可用于定位未知的通路。声明一个节点的 x、y 可锁定位置；有原图边界时提供完整区域坐标。嵌套区室需要显式区域框。layout 回执保存各节点坐标来源和自动边的路径。反馈走线是排版属性，图例中的抑制、结合和证据状态仍按原始关系生成。

自动布局适合单个机制面板。混合数据图、装饰和连续多栏大图应为各面板安排独立区域或分别生成后再组合。给定固定画布时对照 warnings 和导出件检查边界与文字；必要时改 label_at、via、view 或显式坐标。原 SVG 勘误使用 edit。
