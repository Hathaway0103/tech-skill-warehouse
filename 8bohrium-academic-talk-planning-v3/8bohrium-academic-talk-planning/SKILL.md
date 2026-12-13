---
name: 8bohrium-academic-talk-planning
description: 将已有论文、研究记录、图表和数据按指定听众、时长、页数与模板组织成可编辑学术汇报，并保留逐页证据、讲稿、问答和真实渲染记录。
---

# 学术汇报内容组织 v3

## 主流程

1. **读任务和证据。** 读 `/input/case.json`、随案 `task.md`、资源清单和实际附件。保留原始 `case_id`、`output_contract`。确认听众、汇报目标、语言、页数、时长是否含问答、指定模板与原稿。打开关键结果的原图、表和脚注，记录页码、图号或表格行列。
2. **定页序与讲稿。** 用 `scaffold-plan` 生成工作区草稿，用 `inspect` 查看实际模板或原稿。按[页级计划](references/plan.md)填入取舍理由、每页主张、证据、讲稿和版式。给实际口述页分配秒数，预留读图、过渡和规定的问答时间。用 `check-talk` 修正超时。
3. **先落稿，再渲染。** 用 `build` 尽早把可编辑稿件和证据写到 `/app/output` 的版本目录。用 `render` 从最终 PPTX 导出 PDF 和逐页 PNG。检查页序、字体、公式、图注、裁切和备注。
4. **核对结果。** 在 `/app/work` 用 `scaffold-result` 生成草稿，按原始契约填充 `/app/output/result.json`，运行 `check-result` 并打开引用的交付文件。命令和退出码见[运行说明](references/run.md)。

## 交付前核对

- 每个科研内容页有一句 `claim`、`delivery.strength`、`delivery.scope`、来源 `refs` 和可口述的 `notes`。纯导航页可用 `page_type` 标记。核对关键数值的基准、单位、样本和适用范围。
- 默认准备至少 3 条与本研究相关的追问，每条给出短答、回答范围、回看页 `pages` 和来源 `refs`；案例另有要求时以案例为准。
- 口述、计入时限的问答及缓冲总和不超限，`check-talk` 无超时提示。
- 最终 PPTX 可编辑，保留案例要求的模板和对象。PDF、逐页 PNG 与最终稿对应。
- `result.json` 保留原 `case_id` 和契约字段、准确的产物路径与状态。修正 `check-result` 的错误，人工核对退出码 2 提示的约束。

先完成主交付。材料缺失或渲染失败时，先在 `/app/output` 保留能复核的稿件、证据和部分结果，并写明受影响的页和待完成步骤。时间充足时可参考[听众预案](assets/playbooks.json)与[追问库](assets/qa-bank.json)，运行 `verify-claims` 和 `check-artifacts`。

