# 调用与验证

在支持 Skills 的 Agent 中调用 `$8bohrium-academic-talk-planning`。给出实际输入、听众、目标时长、是否含问答、页数、模板或原稿、必讲项及导出要求。普通任务允许只交用户索要的产物。Harbor 正式运行使用安装路径 `/skills/weekly-skill` 和附件约定。

## 运行环境

Python 3.10+，库的版本范围见 [requirements.txt](../requirements.txt)。在普通环境用 `python -m pip install -r requirements.txt` 安装。在平台优先使用 `environment/resources.yaml` 列出的现有库、转换器和字体。PDF 文本及裁图基于 PyMuPDF，原生文本、表格、图表和备注由 python-pptx 写入。建稿、编辑、渲染和契约校验脚本复用第 7 题的本地工具，讲述审计与手册由本包的 `scripts/talk.py` 生成。运行不依赖第 7 题目录。

Linux 可用已安装的 LibreOffice Impress，通过 PATH 或 `SOFFICE` 指定程序。Windows 可用已注册的桌面 PowerPoint 与 `pywin32`。案例提供其他转换器时，按资源说明写一个 JSON 配置，传 `--renderer-config office.json`。配置含 `name` 和 `argv` 字符串数组。使用 `{input}`、`{output}` 或 `{outdir}` 传入路径。以 LibreOffice 为例：

```json
{"name":"LibreOffice Impress","argv":["soffice","--headless","--convert-to","pdf:impress_pdf_Export","--outdir","{outdir}","{input}"]}
```

## 最小调用示例

用户示例请求为“使用 `$8bohrium-academic-talk-planning`，把排队试点记录讲给跨学科同学，60 秒、两页，突出最主要发现。再做一版给项目评审，120 秒、三页，其中含 20 秒问答，讲明比较设计和推广边界。”

两版使用同一份[合成试点记录](../assets/pilot.txt)和[等待时间表](../assets/wait.csv)。在 Skill 根目录运行下列命令，输出目录需可写。

```sh
python scripts/deck.py inspect
python scripts/deck.py check-talk assets/short.json
python scripts/deck.py build assets/short.json demo/short
python scripts/render.py demo/short/deck.pptx demo/short/preview --expect-font "Microsoft YaHei"
python scripts/deck.py check-talk assets/review.json
python scripts/deck.py build assets/review.json demo/review
python scripts/render.py demo/review/deck.pptx demo/review/preview --expect-font "Microsoft YaHei"
```

实际案例用 `python scripts/deck.py scaffold-plan /input/case.json /app/work/plan.draft.json` 生成待填计划。确认脚手架带出的时长、页数、问答预算和模板路径符合 `task.md`。含单位的 `duration`（如 `1.5 min`）和显式单位字段可换算，缺失或没有单位的通用时长留待填写。同时给出模板和起始稿时，脚本提示人工选择。补齐每页内容和布局后，保存计划并运行 `check-talk` 和 `build`。已有计划文件会保留。

**示意输出**。60 秒版先给 12 分钟到 8 分钟的主要结果，再交代两天的比较范围。120 秒版先放比较设计，再呈现中位等待与第 90 百分位，末页集中说明结论边界。讲述预算分别为 55 秒和 95 秒，两版各留 5 秒。长版另有 20 秒问答。这组例子展示同一材料在页序、证据粒度和讲述时间上的变化。

示例使用 Microsoft YaHei。Linux 上缺少该字体时，LibreOffice 会按当地的字体配置选择替代字体。`render.json` 记录 PDF 实际使用的字体和未找到的指定字体。`text_to_review` 提示应在渲染图上复核的文字和符号，例如“12 → 8 分钟”。正式案例按原模板的字体要求验收。

实际任务传入源模板或旧稿运行 `inspect template.pptx --out inventory.json`，依据对象 ID、版式和槽位填[页级计划](plan.md)。把计划、裁图等中间文件放在工作区。将编译结果写入新版本目录。

| 产物 | 核查内容 |
|---|---|
| `deck.pptx` | 真实模板/原稿上的可编辑成稿，含讲稿、过渡和材料定位 |
| `evidence.json` | 每页主张、对象 ID、资料定位、数值核对与不确定性 |
| `talk.json`、`speaker-guide.md` | 听众目标、秒级页序、讲稿、证据强度、取舍理由和问答 |
| `changes.json`、`plan.used.json`、`run.json` | 旧页到新页映射、模板部件与产物哈希、可重跑计划和建稿记录 |
| `preview/slides.pdf`、`slide-NNN.png`、`render.json` | 最终 PPTX 的实际导出、逐页预览与字体检查提示 |

## 正式结果和恢复

先运行脚手架。以下命令以 `/app/output/v1` 为本次实际成稿目录。

```sh
python /skills/weekly-skill/scripts/deck.py scaffold-result /input/case.json /app/work/result.draft.json --artifacts /app/output/v1
```

草稿保留原始 `case_id`，从 JSON Schema、`fields` 或 `required_fields` 提取固定必填字段。值为 `null` 的位置待填写。脚本在标准输出列出该版本内已有的文件，路径相对于 `artifact_root`。按契约选定路径格式并填写实际文件、状态及内容。条件字段、分支和复杂数组按原始契约补齐。缺少结构化契约时根据 `task.md` 填写。每次生成使用新的草稿路径。

将填写后的结果写入 `/app/output/result.json`，然后运行校验。

```sh
python /skills/weekly-skill/scripts/deck.py check-result /input/case.json /app/output/result.json
```

退出码 0 表示结构检查通过。退出码 1 时按标准错误定位并修正，再重跑检查。退出码 2 时按原始契约人工核对脚本未覆盖的约束，记录仍无法核实的内容。打开每个引用文件，核对科学陈述以及文件是否来自最终版。

- 缺图、低清或 OCR 读数冲突时回看原页及补充材料。必要时缩小主张范围，保留可信数据并记录缺口。简写、上下标、公式、图号和参考文献逐项对照原件和预览。
- 模板必用槽位与内容冲突时回查母版和旧页，压缩文字或移入备注。用户要求保留的对象用原对象演练。组形、动画、可编辑公式或特殊隐藏页采用案例提供的 Office 工具，核对成稿属性。
- 导出时可重复传 `--expect-font`。核查 PDF 字体、别名、缺字与实际显示。用渲染图核对警告页。若替换字体获准，记录替代项及换行。PPTX 与 PDF 页数不同，先确认隐藏页、备注页和导出范围。
- 导出失败时检查实际工具命令、依赖和路径，使用具备 PPTX 渲染能力的替代工具重试。依然失败或接近预算时先保存可用的 PPTX、证据和部分状态。HTML 或独立绘制的预览无法证明 PPTX 导出链路。每次修订用新的版本路径，记录修复和实际核验范围。

本说明对应 [玻尔第 8 题题面](https://play.bohrium.com/challenge/challenge-20870c35/guide)。可选 GitHub 附加分使用可匿名访问的作品链接，填入提交根目录的 `GITHUB_URL.txt`。

## 可选核验

用 `verify-claims assets/short.json` 复查数字绑定。若返回 1，检查绑定错误或数值冲突。返回 2 表示有数字待回看，例如来自文字记录的样本数和观测时间。逐页结果也写入 `evidence.json` 的 `numeric_checks`。

用 `check-artifacts demo/review` 对照成稿和预览的版本。返回 1 时排查版本混用或数值冲突。返回 2 时回看缺失的预览、问答页链接或版面提示。按需把命令输出存入工作区。

## 对照复现

比较基础 Agent 和 Skill Agent 时使用同一份材料、同一个任务、模型和运行预算，记录工具版本和实际状态。对两边的最终稿逐项核对主张来源、错误数值、超时页、问答回看页、导出修正次数和返工次数。稿件、预览和核验清单分别留档，以便复核同一页。正式案例和白板由平台运行。
