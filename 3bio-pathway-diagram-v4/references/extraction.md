# 从主张到图元

## 先做来源清单

按「材料版本、页码或面板、原句、对象、条件、证据强度」记一行。原文、图注、源表的职责不同。重绘数值先查表头和计量单位，复制作图样式时对照图面，核实因果方向时回到正文。不同条件下的结果分面保留。

```json
{"s":{"file":"example-source.txt","locator":{"file":"example-source.txt","quote":"Protein A binds cytosolic protein B."}}}
```

sources 接受 ID 映射，也可用带 id 的数组。locator 可写页码、图号或行号字符串。对象形式可只写 `{"page":3}`，按提示人工核对位置。提供 quote 时，程序在 UTF-8 文本、Markdown、CSV 和 TSV 中归一空白后逐字核对。无定位或引文找不到时保留草稿并写入 locator_issue。未找到原文件或哈希不符时停止。locator_verified 仅表示文本包含该引文。页码归属、PDF 图注、否定词、前后条件和语义关联要另查。文件哈希用于后续版本比对。

## 实体和区室

| 材料呈现 | 落图前确认 |
| --- | --- |
| 基因与蛋白同名 | 分别设 ID 和 entity_type。按来源物种的官方符号和大小写核对 official_symbol。旧称写 aliases，物种前缀按原文保留。 |
| 家族或复合物 | 保留集合层级。有明确成员时列出 members。勿把集合结论转给每个成员。 |
| 亚细胞定位 | 仅在来源支持时填 parent 和 allowed_regions。跨膜实体用 membrane 指向膜带，胞质内的转录因子要复核状态及时间。 |
| 修饰或转位 | 每种状态单独成节点，保留共享的已证实 canonical_id、species。状态写 state，位置用独立实例。 |
| 无法判定的身份 | 保留原名和原始措辞。功能角色缺失分子类别时在 uncertainties 里写清影响。 |

## 关系提取表

下列为虚构的字段示例。每条边都要有独立 id 和实际 refs。完整示例如下。

```json
{"id":"eAB","from":"A","to":"B","relation":"bind","refs":["s"]}
```

| 材料字样 | 对应字段与复核点 |
| --- | --- |
| A 激活或抑制 B | from 为 A，to 为 B，relation 为 activate 或 inhibit。检查否定和条件。 |
| A 与 B 结合或相关 | 分别用 bind、associate。材料仅报告相关时保留无向线。 |
| 推测 B 抑制 R | 从 B 指向 R，使用 inhibit 和 `"certainty":"proposed"`。 |
| A 在指定位置修饰 B | 从作用者指向对象。根据原文选 phosphorylate、dephosphorylate、ubiquitinate 或 modify。材料确证的位点写在 label。后续激活需要另一条证据。 |
| 招募、转运 | recruit 的两端是作用者与被招募对象。transport 或 translocate 的两端代表同一实体的不同位置。 |
| 底物、产物与催化 | 各底物经 substrate 指向过程，过程经 product 指向各产物。催化者经 catalyze 指向过程。 |
| 模板与表达产物 | 转录模板经 transcribe 指向 RNA，翻译模板经 translate 指向蛋白。调控因子另画调控边。 |
| 仅说明两者差异 | 画源表图。保留量纲、误差定义和材料已报告的比较结果，避免推断新机制。 |

## 交付前逐项对读

1. 从最终图的每个科学对象反向找到证据。抽查同名、分支、反馈、跨区室和不确定关系。
2. 对照数据点及图例，查缺失值、颜色、区间上下界、组别、排序和单位。多面板按 id_map 和 translate 核对。
3. 按实际尺寸查看 PDF 和 PNG，核对字形、端点、图例、比例、边界、连线遮挡。编辑后重新导出并比对未涉及区域。
4. 处理证据记录与导出回执中的未解决项，补齐工单要求的路径和字段。按需运行 audit 或 check-result。
