---
name: 4bohrium-apparatus-workflow
description: 根据实验方法、装置清单、研究方案、原论文、数据表或现有图稿绘制与修订实验装置图、工艺流程图和科研技术路线图。适用于需要核对部件与端口、物料方向、分支回流、阶段依赖、图例或导出规格，并交付可编辑 SVG、真实 PDF/PNG 和逐项证据的任务。覆盖玻尔第 4 题。
metadata:
  version: "1.0.0"
---

# 实验装置图与技术路线图

## 读取任务和材料

- 玻尔环境先读 `/input/case.json`、`/input/task.md`、实际附件和可用的 `environment/resources.yaml`。保留原始 `case_id` 和 `output_contract` 的字段、路径、枚举和层级。Skill 根目录为 `/skills/weekly-skill`，中间件在 `/app/work`，最终产物和 `result.json` 在 `/app/output`。
- 先列出本例必交的图、改稿范围、语言、尺寸、分辨率、字体和文件名。查装置清单、完整方法段、流程说明、原图与图注。PDF 用实际页面核对 OCR 或文本提取，重点查看流程编号、端口、上/下标、单位、剂量符号和面板。每种材料保留文件版本或 SHA-256。
- 按[语义与栅格规格](references/workflow.md)建结构化中间稿。实体、部件数量、端口、单位、节点、方向、分支条件及输入输出均绑定可回看的定位。定位具体到 PDF 页/图号/面板、段落、表格行列或 SVG 对象 ID。同名部件按实际位置或编号区分。读到来源冲突时保留两处定位、受影响的关系和采用依据。无法确认的范围写入不确定性；只绘制被材料支持的内容。

## 选择生成或编辑方式

- **装置图、工艺流程和技术路线图**。用 `workflow` 从节点、端口和连接生成分层 SVG 与证据表。装置图按部件和实际装配关系布局，分别核对进/出口、物料流、回路、信号和供能。路线图保留原编号、主序列、并行、汇合、失败返回和终止条件。若工艺有分流或合流，应确认材料明确的汇合点，避免把线相交当成汇合。
- **需要物理外形、仪器局部剖面、子图、图表或机制图**。按[图稿规格](references/figure-model.md)用 `build` 指定可编辑形状、区域、标注和坐标。可以先用 `workflow --figure-spec` 得到基础规格再迭代。依据真实输入核对比例、尺寸和几何外形，未知比例可显示示意标签。数据图从实际 CSV/TSV 列或原表转出的 CSV 取值，保留原工作表/行/列映射和缺失值含义。生物机制子图按[原始证据核对](references/biological-evidence.md)读取原论文、图注和补充材料；题面指定 figure03 时逐条依据原始来源与实际物种、条件和面板核对。
- **局部改稿**。以真实源文件为版本基础。用 `inspect` 找 SVG 对象或文字节点，`edit` 在副本上执行指定修改，保留可编辑的未改对象与图层；通过修改回执和渲染前后对照确认范围。其他原生格式沿用对应编辑工具，导出实际 SVG、PDF 和 PNG。仅有栅格底图时记录原底图和实际可编辑的对象范围。

## 导出与复核

运行命令、依赖、示例和回退策略见[运行手册](references/runtime.md)。

```sh
python <skill>/scripts/figure.py workflow workflow.json <output>/figure.svg --record <output>/evidence.json --figure-spec <output>/figure.spec.json
python <skill>/scripts/figure.py export <output>/figure.svg <output>/figure --formats pdf,png --dpi 300 --require-embedded-fonts --flatten-rgb '#FFFFFF'
```

- 打开最终预览，按来源依次检查实体、接口、箭头端点、流向、支路、步骤编号、颜色/线型与图例、数据值和单位。修复交叉歧义、文字遮挡、画布裁切和乱码。导出记录使用实测页面尺寸、像素、DPI、字体嵌入及颜色模式，调用前用题面参数替换示例值。选择支持全部字形的本地字体；有指定字体时用 `--expect-font` 验证。将实际渲染、检查结论及人工待确认项区分记录。
- 将版本、图稿、导出件、元素来源、数据映射、修改记录与不确定性按原始 `output_contract` 写入 `result.json`，运行 `check-result` 并核对每个被引用文件可打开。材料缺失、材料有但不可判定、运行失败分别记录。先保存已核对的阶段产物；如只完成部分任务，指明缺项与对应影响。示例只验证接口，正式运行每次从实际输入绘制。
