---
name: bohrium-scientific-data-figures
description: 从科研表格、统计结果或原论文材料生成和修订可编辑数据图表。用于柱线散点、箱线、热图、饼图和多面板图，核验图元与源行列、单位、误差线、图例及投稿导出，支持保留原 SVG 图层的定点改稿。
---

# 科研数据图表生成与编辑

交付可编辑图稿、实际渲染的 PDF/PNG 和可双向查找的图元证据。用原数据和实际改稿要求决定内容，保留统计口径与源文件版本。

## 执行

1. **读取原件。** 先读任务和各附件，定位工作表、原论文页码、表号和原图面板。记录单位、倍率、组序、统计量、误差类型、显著性比较范围、样本量及缺失值约定。PDF 表格转成 CSV 时同时记录每行的原件定位和原文件版本。若有原数值表，从表中制图。只有原图时，按任务范围选择保留原图源文件、标注难以取得数值的部分，或把经授权的读图估值标为近似并给出精度。
2. **按材料写制图规格。** 读 [制图规格](references/spec.md)，从实际输入建立 JSON。核对坐标变换、单位、分组键、类别顺序与对照语义。误差线读取原报告的上下界或幅度。样本量和显著性文字附来源定位，并与图注一致。展示趋势时保留缺测造成的断点。按目标物理尺寸、字号、配色和图例设置绘图。
3. **出图或改稿。** 在 Skill 根目录下执行下列命令。`build` 生成新图。对本 Skill 生成的图用 `restyle` 调样式，程序会比较原始数据校验和和图元映射。对既有 SVG，用 `inspect-svg` 查对象 ID，以 `edit-svg` 编辑指定文字或呈现属性。超出程序范围的图型或源格式用环境原生工具生成或编辑，同时保留数据关联、源结构与实际操作记录。完整调用见 [运行与验收](references/runtime.md)。

   ```sh
   python -B scripts/figure.py build /app/work/figure.json /app/output/figure
   python -B scripts/figure.py restyle /app/output/figure /app/work/style.json /app/output/revised
   python -B scripts/figure.py edit-svg /input/figure.svg /app/work/edits.json /app/output/edited
   ```

4. **核对实际成品。** 打开 PNG、PDF 和 SVG，逐面板检查图元、刻度、单位、科学名称、图例、误差线、样本量、显著性、位置和裁切。用 `figure.audit.json` 的 `marks` 和 `by_source_cell` 抽查源数据和 SVG 对象双向一致，核实字体、页面尺寸、像素、DPI 和要求的色彩条件。针对改图对比改前后的数据、标注及图层。把实际复核过的对象、人工修改、未解决的问题和结论写入运行结果。

## Harbor 运行

- 按本题约定将 Skill 装在 `/skills/weekly-skill`。读取 `/input/case.json`、任务说明及 `environment/resources.yaml` 提供的附件和实际工具。依据案例原始材料确定实体和数值，核对图表数据与主来源之间的引用。
- 中间表、规格和诊断写入 `/app/work`。最终图稿、预览、证据和 `result.json` 写入 `/app/output`。以案例实际 `output_contract` 决定键、类型、文件名和路径。填入原始 `case_id` 与全部约定字段，列出输入标识、主结果、证据定位、修改记录、运行状态及不确定性。
- 优先保存已验证、能独立打开的产物。遇到缺列、歧义、字体缺字、目标格式失败时，在可修复处更正规格并重跑。材料缺失、结论无法判断和工具失败分别记录，注明受影响的图元或文件。以案例合同允许的状态标记阶段性结果。
- 署明操作者手工确认了哪些内容。现场读入真实附件再生成最终结果，使用平台记录的运行轨迹与评测数据。
