---
name: 8bohrium-academic-talk-planning
description: 将已有论文、研究记录、图表和数据按指定听众、时长、页数与模板组织成可编辑学术汇报，并保留逐页证据、讲稿、问答和真实渲染记录。
---

# 学术汇报内容组织 v4

## 主流程

1. **读任务和证据。** 读 `/input/case.json`、随案 `task.md`、资源清单和实际附件。保留原始 `case_id`、`output_contract`。确认听众、汇报目标、语言、页数、时长、时长是否含问答、指定模板与原稿。打开关键结果的原图、表和脚注，记下页码、图号或表格行列。
2. **定页序与讲稿。** `scaffold-plan` 生成工作草稿，`inspect` 看清实际模板或原稿的版式与槽位编号。按[页级计划](references/plan.md)填每页主张、证据、讲稿、版式和取舍理由。给口述页分配秒数，预留读图、过渡和规定的问答时间。
3. **一次建稿，一次改完。** `build` 会把整份计划跑完，把所有问题一次写进 `build_errors.json`。**不要一个字段改一轮**：读完全部 `errors` 和 `warnings`，一次改完，再 `build` 一次。有问题的页会被跳过并记录，其余页照常出稿，输出目录永远存在——不要因为报错就删掉版本目录重来。
4. **确认页面上真有东西。** `check-content` 直接打开 `deck.pptx`，数每页可见文字、对象数和文字溢出。出现 `blank page` 必须修掉；`no speaker notes` 说明这一页的主张没人讲。
5. **渲染再交。** `render` 从最终 PPTX 导出 PDF 与逐页 PNG，检查页序、字体、公式、图注、裁切和备注。最后用 `scaffold-result` + `check-result` 写 `/app/output/result.json`。命令与退出码见[运行说明](references/run.md)。

## 一页合格的样子

`claim` 是观众读完这一页该记住的那一句，必须**作为页面对象真的落在幻灯片上**（`objects` 里的 `text`），不能只写在计划里给评审看。页面全空时 `build` 会把 claim 兜底塞进文本框并记 warning，那是补救，不是设计。

- `claim` 写结论，不写主题。差：「介绍我们的方法」；好：「稀疏观测贡献了 78% 的误差」。
- `delivery.strength` 写这句话凭什么可信。差：「实验验证」；好：「同一数据集两组对照，单次消融」。
- `delivery.scope` 写它管到哪为止。差：「可以推广到其他任务」；好：「仅限 200 条观测、40% 缺失率的单一数据集」。
- `refs` 只能指向 `sources` 里真实存在的键；`sources` 的 `locator` 写页码、图号或行范围，不写「见论文」。
- `notes` 是能直接念出口的稿子。写完按中文约 220 字/分钟自己算一遍，和 `delivery.seconds` 对得上。

## 怎么读 build_errors.json

`completed`（退出码 0）表示已出稿且检查无错误。`partial`（2）表示已出稿且仍有问题待修，跳过的页见 `evidence.json` 的 `skipped_pages`。`outline`（2）表示交付记录保存在版本目录中，PPTX 待生成。`failed`（1）时先查看错误记录。

`errors[].page` 是计划页号，`null` 表示整份计划的错。先修带页号的，再修全局的。`warnings` 不影响交付，但 `needs ... in ... box` 那条说明文字放不下，靠自动缩放硬挤会让字号小到看不见，按提示砍字更好。

## 交付前核对

- 每个科研内容页有 `claim`、`strength`、`scope`、`refs` 和可口述的 `notes`；纯导航页用 `page_type` 标记。关键数值的基准、单位、样本和适用范围都对得上原件。
- 至少准备 3 条与本研究相关的追问，每条有短答、回答范围、回看页 `pages` 和来源 `refs`；案例另有要求时以案例为准。
- 口述、计入时限的问答和缓冲总和不超限，`check-talk` 不报超时。
- `check-content` 无 `blank page`，`render.json` 的 `issues` 为空或已在 `result.json` 说明原因。
- 最终 PPTX 可编辑，保留案例要求的模板与对象；PDF、逐页 PNG 与最终稿一一对应。
- `result.json` 保留原 `case_id` 和契约字段、准确的产物路径与状态。修正 `check-result` 报的错，人工核对退出码 2 提示的约束。

## 失败时

先保主交付：只要有 `plan.json`，`build` 就会产出讲稿、时间轴、证据和 HTML 之外的全部可复核文本；缺 python-pptx 时仍然给手册，只是没有 PPTX。渲染不了的，把 `render.json` 的 `issues` 抄进交付说明，并写明哪几页只能靠 PPTX 本身核验——不要用截图或自绘预览冒充真实导出。

材料缺失时缩小主张范围、保留可信数据并记录缺口，不要编造页码或数值。时间充足时再参考[听众预案](assets/playbooks.json)与[追问库](assets/qa-bank.json)，跑 `verify-claims` 和 `check-artifacts`。
