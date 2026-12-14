---
name: bohrium-scientific-data-figures
description: 从科研表格或原论文材料制作和修订可编辑数据图表。支持柱形、折线、散点、箱线、热图、扇区和多面板图，核验数据、标注、源行列与导出，并支持定点编辑原 SVG。
---

# 科研数据图表生成与编辑 v1.1.0

产出可编辑 SVG、PDF 和 PNG。为图元记录原单元格、输入指纹和实际几何回读，保留图表的单位、量级和统计口径。

## 在 Harbor 里执行

从 /skills/weekly-skill 运行。读取 /input/case.json、/input/task.md 和可用资源清单 environment/resources.yaml。工作文件放 /app/work，交付文件放 /app/output。

```sh
python -B scripts/figure.py init-result /input/case.json /app/output --snapshot /app/work/output_contract.snapshot.json
python -B scripts/figure.py build /app/work/figure.json /app/output/figure --bundle-data --result /app/output/result.json
python -B scripts/figure.py verify /app/output/figure
python -B scripts/figure.py check-result /input/case.json /app/output/result.json
```

1. **读原件。** 核对工作表、表题、页码、原图面板、测量名称、单位、倍率、组别、对照、误差定义、样本量和缺值约定。原件是 PDF 时，用 `prep` 提取页面预览、文字坐标和候选表。把确认过的表值整理成 CSV，按行附加原件定位列。仅有图形时，按委托保留原图或在获准读图后标注估算精度。
2. **制图。** 从真实数据写规格，参照下方的制图规格。误差用原件提供的上下界或幅度，显著性符号和样本量注明证据。折线保留缺测断点，柱图保留缺值类别与脚注，热图用斜线区分缺值。先过源字段预检，再查看导出文件。多面板作图时核对量纲、类别、色标及面板对齐。
3. **修订。** 以 `restyle` 调整本工具生成图的外观。数据指纹校验会拒绝改变源数据和图元映射的修订。已有 SVG 先 `inspect-svg`，再用 `edit-svg` 按对象 ID 和子级索引改文字或呈现属性。提供改稿依据。PDF 或转曲文字用原件取证后按数据重建，并向结果说明重建范围。
4. **收口。** 核对预览和源文件，按案例实际 `output_contract` 补齐 `result.json`。填写任务需要的图件、原始数据版本、文件路径、变更记录和不确定性。`init-result` 生成的是占位草稿。`--result` 只为兼容的 `files` 路径列表附加实际产物。根据证据填写其他字段、恢复准确状态，并逐项验证案例的自然语言要求。

[制图规格](references/spec.md) · [运行与验收](references/runtime.md) · [选图与数据绑定](references/chart-patterns.md) · [人工复核清单](references/checklist.md)

## 状态与恢复

| 命令退出码 | 图件状态 | 后续操作 |
| --- | --- | --- |
| 0 | completed | 完成自动阶段，打开实际图件复核 |
| 2 | partial | 产物已保留。查看警告、缺失行、失败面板、预览差异或审计降级 |
| 1 | blocked | 检查失败原因。修正规格、输入或运行环境后重试 |

`check-result` 的 0、2、1 分别表示通过、通过但有待核事项、失败。未知或复杂合同按原始案例复核。输出目录已有成品时，程序写入带 `_v2` 等后缀的新目录，并打印实际路径。用该路径更新交付清单。

| 问题 | 操作 |
| --- | --- |
| 缺列、组别未映射、数值格式异常 | 按诊断中的 JSON 路径、源行号及候选列修正规格；在复核前保留原数据 |
| 百分数超出常规范围、量级异常 | 回查源材料和变换，记录适用定义和人工确认 |
| 中文缺字、SVG/PDF 字体不同 | 查看实际图和字体报告，按环境选择字形兼容的字体 |
| 源 SVG 无可编辑文字 | 取证后按原数值重建。记录处理范围和源定位 |
| 缺 PyMuPDF | Matplotlib 仍能出图，PDF 内部检查会标明未完成。根据实际工具完成复核 |

主审计中的 `verification` 来自已经布局的画布。用 `marks`、`by_source_cell` 和源文件哈希反查图元。在大图中，主审计附样例及总数，全量行列和图元 ID 在 `figure.marks.jsonl`。`verify` 复查导出文件哈希、源文件、对象 ID 和回读记录，并保留人工复核状态。 [验证方法](references/novelty.md)
