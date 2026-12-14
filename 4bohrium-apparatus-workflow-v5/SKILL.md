---
name: 4bohrium-apparatus-workflow
description: 根据实验方法、装置清单、研究方案、原论文、数据表或现有图稿绘制与修订实验装置图、工艺流程图、科研技术路线图、生物通路图和定量图。适用于需要核对部件与端口、物料方向、分支回流、阶段依赖、通路激活抑制、区室包含、图例或导出规格，并交付可编辑 SVG、真实 PDF/PNG 和逐项证据的任务。覆盖玻尔第 4 题。
metadata:
  version: "v5"
---

# 实验装置图与技术路线图

## 快速通道

1. 读 `/input/task.md`、`/input/case.json` 和实际附件。逐图列明工单动作、目标面板、指定原件及版本、必交文件名与规格。保留原 `case_id` 和 `output_contract` 全部字段。实际材料优先于领域标签。
2. 在 `/app/work` 列「对象 ID｜原名及状态｜端口或区室｜起点→终点、步骤或数据列｜数值单位与条件｜refs｜待确认」。逐项回读来源，确认后写规格。简单任务可以直接把清单写成规格的事实字段。
3. **先看是否要求修改原件**，再按下表为每件图稿选命令。每个 `/app/work/figures/<图名>.spec.json` 对应一个 SVG，文件前缀按工单指定。只读相关样例的字段结构，所有内容从本例提取。
4. 一次 `fullcase` 生成各图、真实导出件、证据和结果草稿。查看预览并修正，补全 `result.json`，最后运行 `check-result`。先保住每幅图可核验的核心和部分结果，再精修。预算为 64 次请求、900 秒、每响应含推理 16384 tokens，按当前案例独立执行。

| 当前任务 | 路径和要点 | 合成样例 |
| --- | --- | --- |
| 修改已有 SVG 的文字、关系、数据或图层 | 先 `inspect`，用 `edit` 改副本。批量时写 `source_svg`、`sources`、`operations`，可用 `input_sha256` 锁定原件。保留未改部分 | [编辑](assets/example-edit.json) |
| 装置、工艺、管路与流向 | `workflow` 用 components、ports 和 connections。分别标物料、回流、测量、装配、信号和供能 | [装置](assets/demo-apparatus.json) |
| 技术路线、并行与判定 | `workflow` 用 step 保留原编号，sequence 表依赖，feedback 表有条件回退 | [路线](assets/demo-roadmap.json) |
| 生物机制、激活抑制、区室包含 | `build` 用 regions、nodes、edges。按原始论文面板逐边核对作用对象与直接性，尤其是 figure03 | [通路](assets/demo-pathway.json) |
| 表格驱动的数据图或自由布局 | `build` 用 charts 绑定原表，也可混排 nodes、geometry。需要端口自动布线的装置加局部放大或数据面板可在 `workflow` 扩展 view | [数据](assets/example.json) · [混排](assets/demo-detail.json) |

原图仅作参考且明确要求重新绘制时按新图走。其他原生文件用对应工具改副本，保留原层及差异。只有栅格或扁平 PDF 时保留底图、单独建立可编辑覆盖层，说明无法恢复的结构。不可将整图截图当可编辑交付。详见[选择命令和局部放大](references/routing.md)。

## 运行

```sh
F=/skills/weekly-skill/scripts/figure.py
mkdir -p /app/work/figures /app/output
# 仅在改稿时先对实际原件执行 inspect。返回 path 从根起算，使用该路径时省略 id
# python "$F" inspect /input/original.svg > /app/work/original-index.json
# 写好各图规格后执行。按工单替换格式、DPI、尺寸及底色要求
python "$F" fullcase /app/work/figures /app/output --case /input/case.json --formats pdf,png --dpi 300
# 填完结果后执行。用重复的 --artifact 传实际必交相对路径
python "$F" check-result /input/case.json /app/output/result.json
```

- 单份规格也可叫 `spec.json`。多图同目录允许混合新绘和改稿，每份改稿各自指定原稿路径。单图可用 `--source 原件.svg`。相对表路径和 `source_svg` 相对规格文件。尺寸、字体、格式不同时按[运行手册](references/runtime.md)逐图执行后合并。
- 指定物理尺寸要写进源图。`--width-mm`、`--height-mm` 只核验。需要字体嵌入、指定字体或不透明白底时分别加 `--require-embedded-fonts`、`--expect-font "字体族"`、`--flatten-rgb "#FFFFFF"`。先检查环境实际有何工具和字体。
- 契约特殊字段用 `--result-template` 和 [`$from` 映射](references/runtime.md#生成结果草稿)。重跑前保存手工修改，确认可以重新生成草稿才加 `--replace-result`。只向输出目录写本例的真实交付及允许的记录。

## 读取与核对

1. 科学实体、接口、每条边、数据系列、关键标注和修改均绑定 `refs`。每条引用在 `sources` 写 `file`、`locator` 和版本或文件 SHA-256。定位到页与图号/面板、段落、表行列、CSV 行与列名或 SVG 对象 ID。禁止用“见原文”“见论文”替代精确位置。纯排版才用 `decorative:true`。
2. 装置区分同名实例、接口侧和进出角色，从各入口沿实际路径走到产物或废料，逐条复核支路、回流、安装与信号。路线逐阶段列目标、方法、输入、输出、并行依赖、汇合、判定阈值和终止条件。要求可见的条件或参数写进标签。[核对表](references/apparatus-workflow-evidence.md) · [流程规格](references/workflow.md)
3. 生物图回看原始图和图注，扫描件 OCR 后回查原页的符号、上下标和条件。用[面板对应表](references/biological-evidence.md)区分干预、读出、相关、直接或间接作用。检查作用方、受体、区室及反馈目标。用有方向的箭头、抑制 T 端、可逆双开端、无向关联和推断虚线，逐类给出图例或准确标注。
4. 图表读取真实数据，核对行列、分组、单位和处理方法。工作表转 CSV 保留文件、工作表及单元格对应。空白、零、低于检测限须区分。来源明确的空值可用 `missing:"gap"` 断线。改数据图也要留下原始数据映射及未改区域依据。[图稿和编辑规格](references/figure-model.md)

## 完成判据与异常处理

- **逐项反查**。从工单逐项找 SVG ID、来源和预览位置，再从图上反查每条关系、分类和数字。覆盖实体、空间关系、数据编码、图例标注、可编辑源、真实导出。改稿比对原件哈希、目标前后值和未改对象。保存实际版本、重绘参数及已执行的复核，未做的人工确认标待核。
- **打开真实 PDF/PNG**。检查中文、符号、端点、标签、图例、裁切、尺寸、DPI、字体和颜色。检查 `warning:` 及各图导出报告。穿盒或遮挡先调 `via`、`label_at`、槽位或画布。核对真实汇合，不能改动科学关系来避让。每次改图从最终源图重新导出和核验。
- **有缺项**。材料缺失、无法判断、执行失败分开记录。冲突并列原文位置，在 `uncertainties` 标受影响对象和限制。渲染器不足时可用内置后备，缺字先检查可用且有覆盖的字体，记录替代。仍失败保留 SVG、证据、可用导出和 `result.json`，列出缺件与原因。
- **最终状态**。`fullcase` 返回 2 先看 `review:` 和 `case-evidence.json` 的 delivery，1 查输入或命令。退出 0 也可能仍是草稿。逐字段填主结果、实际路径、状态、来源、修改和不确定性，按原约定处理必填字段及允许的枚举。只有全部必交件与科学内容复核通过才填完成状态。不得把未通过的文件列为已交付。
