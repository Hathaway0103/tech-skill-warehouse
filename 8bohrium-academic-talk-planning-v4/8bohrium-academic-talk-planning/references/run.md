# 调用与验证

在支持 Skills 的 Agent 中调用 `$8bohrium-academic-talk-planning`。给出实际输入、听众、目标时长、是否含问答、页数、模板或原稿、必讲项及导出要求。普通任务允许只交用户索要的产物。Harbor 正式运行使用安装路径 `/skills/weekly-skill` 和附件约定。

## 运行环境

Python 3.10+。`python-pptx` 是**唯一必需的第三方库**：它写 PPTX，也是 `build`/`check-content` 读回自己产物时用的库。没有它时 `build` 仍会跑完整份计划，交出 `talk.json`、`speaker-guide.md`、`evidence.json` 和一条明确的环境限制错误，只是没有 `deck.pptx`。

其余依赖全部可选，缺了就降级、不中断：

| 能力 | 首选 | 备选 | 都缺时 |
|---|---|---|---|
| PDF 导出 | LibreOffice Impress（PATH 或 `SOFFICE`） | 桌面 PowerPoint + `pywin32`；或案例给的转换器 | `render.json` 记 `issues`，只出文档不出预览 |
| PDF 光栅化 | PyMuPDF | `pdftoppm` / `pdftocairo`（poppler） | 保留 `slides.pdf`，不产出逐页 PNG |
| PDF 文字、字体核对 | PyMuPDF | `pdftotext` / `pdffonts` / `pdfinfo`（poppler） | 只核对 PPTX 侧，`render.json` 记明未核对 |
| PDF 内裁切插图 | PyMuPDF | 先自行导出 PNG/JPEG | 该图改用 PNG 引用，或只在 `evidence.json` 记录页码 |

Linux 用已安装的 LibreOffice Impress，通过 PATH 或 `SOFFICE` 指定程序。Windows 可用已注册的桌面 PowerPoint 与 `pywin32`。案例提供其他转换器时，按资源说明写一个 JSON 配置传 `--renderer-config office.json`；配置含 `name` 和 `argv` 字符串数组，用 `{input}`、`{output}` 或 `{outdir}` 传入路径：

```json
{"name":"LibreOffice Impress","argv":["soffice","--headless","--convert-to","pdf:impress_pdf_Export","--outdir","{outdir}","{input}"]}
```

## 最小调用示例

用户示例请求为「使用 `$8bohrium-academic-talk-planning`，把排队试点记录讲给跨学科同学，60 秒、两页，突出最主要发现。再做一版给项目评审，120 秒、三页，其中含 20 秒问答，讲明比较设计和推广边界。」

两版使用同一份[合成试点记录](../assets/pilot.txt)和[等待时间表](../assets/wait.csv)。在 Skill 根目录运行，输出目录需可写：

```sh
python scripts/deck.py check-talk assets/short.json
python scripts/deck.py build assets/short.json demo/short
python scripts/deck.py check-content demo/short
python scripts/deck.py render demo/short/deck.pptx demo/short/preview --expect-font "Microsoft YaHei"
python scripts/deck.py check-talk assets/review.json
python scripts/deck.py build assets/review.json demo/review
python scripts/deck.py render demo/review/deck.pptx demo/review/preview --expect-font "Microsoft YaHei"
```

**示意输出**。60 秒版先给 12 分钟到 8 分钟的主要结果，再交代两天的比较范围。120 秒版先放比较设计，再呈现中位等待与第 90 百分位，末页集中说明结论边界。讲述预算分别为 55 秒和 95 秒，两版各留 5 秒；长版另有 20 秒问答。这组例子展示同一材料在页序、证据粒度和讲述时间上的变化。

`inspect` 单独使用时，对实际案例的模板或旧稿运行 `python scripts/deck.py inspect template.pptx --out inventory.json`，依对象 ID、版式和槽位编号填[页级计划](plan.md)。计划、裁图等中间文件放工作区，编译结果写新版本目录。

## 一次建稿，一次改完

`python scripts/deck.py scaffold-plan /input/case.json /app/work/plan.draft.json` 生成待填计划。确认脚手架带出的时长、页数、问答预算和模板路径符合 `task.md`；含单位的 `duration`（如 `1.5 min`）会换算，无单位或缺失的留待填写；同时给出模板和起始稿时脚本提示人工二选一。

填完运行 `build`。它**不会在第一个错误处停下**：逐页把能建的页建成，把全部问题写进 `build_errors.json` 再退出。所以一次 `build` = 一次完整的体检报告，改完再跑一次即可，不要一个字段改一轮。

退出码与 `status` 对应：

| 退出码 | `status` | 含义 |
|---|---|---|
| 0 | `completed` | 全部计划页建成，`errors` 为空 |
| 2 | `partial` | 已生成 PPTX，仍有问题待修。跳过的页见 `evidence.json` 的 `skipped_pages` |
| 2 | `outline` | 只出讲稿、时间轴和证据，没有 `deck.pptx`（通常是缺 python-pptx） |
| 1 | `failed` | 连计划都没读进来，只有 `build_errors.json` |

在可写的新版本目录中，失败原因记录在 `build_errors.json`。修订稿使用新的版本目录。

```sh
python scripts/deck.py build /app/work/plan.json /app/output/v1
python scripts/deck.py check-content /app/output/v1
```

`check-content` 打开 `deck.pptx` 逐页数可见文字、对象数、文字溢出和讲稿字数，是「页面上真有东西」的硬证据。退出码 1 表示有空白页，2 表示有溢出或缺讲稿，0 表示干净。

## 产物

| 产物 | 核查内容 |
|---|---|
| `deck.pptx` | 真实模板/原稿上的可编辑成稿，含讲稿、过渡和材料定位 |
| `evidence.json` | 每页主张、`deck_slide` 序号、对象 ID、资料定位、数值核对与不确定性 |
| `talk.json`、`speaker-guide.md` | 听众目标、秒级页序、讲稿、证据强度、取舍理由与问答 |
| `changes.json`、`plan.used.json`、`run.json` | 旧页到新页映射、模板部件与产物哈希、可重跑计划与建稿记录 |
| `build_errors.json` | 本次全部 `errors`（带页号）与 `warnings`，以及已建成的页清单 |
| `preview/slides.pdf`、`slide-NNN.png`、`render.json` | 最终 PPTX 的实际导出、逐页预览、字体与 `issues` |

## 正式结果和恢复

先运行脚手架，以下命令以 `/app/output/v1` 为本次成稿目录：

```sh
python /skills/weekly-skill/scripts/deck.py scaffold-result /input/case.json /app/work/result.draft.json --artifacts /app/output/v1
```

草稿保留原始 `case_id`，从 JSON Schema、`fields` 或 `required_fields` 提取必填字段，值为 `null` 处待填；标准输出列出该版本已有文件（相对 `artifact_root`）。按契约选定路径格式，填实际文件、状态及内容。条件字段、分支和复杂数组按原始契约补齐；缺结构化契约时依 `task.md` 填。每次生成使用新的草稿路径。

```sh
python /skills/weekly-skill/scripts/deck.py check-result /input/case.json /app/output/result.json
```

退出码 0 结构检查通过；1 按标准错误定位修正后重跑；2 按原始契约人工核对脚本未覆盖的约束，并记录无法核实的内容。打开每个引用文件，核对科学陈述与版本一致性。

- 缺图、低清或 OCR 读数冲突时回看原页与补充材料，必要时缩小主张范围、保留可信数据并记录缺口。简写、上下标、公式、图号和参考文献逐项对照原件与预览。
- 模板必用槽位与内容冲突时回查母版与旧页，压缩文字或移入备注；要求保留的对象用原对象演练。组形、动画、可编辑公式或特殊隐藏页采用案例提供的 Office 工具，核对成稿属性。
- `render.json` 的 `issues` 逐条处理：缺光栅化器时说明只有 PDF；缺字体时记录替代项与换行；PDF 与 PPTX 页数不同先确认隐藏页、备注页和导出范围。可重复传 `--expect-font` 核查字体、别名与缺字。
- 导出彻底不可用时，保留 PPTX、证据与讲稿，把 `issues` 原文写进交付说明，并写明哪几页只能靠 PPTX 本身核验。HTML 或自绘预览不能证明 PPTX 导出链路。每次修订用新的版本路径，记录修复与实际核验范围。

本说明对应 [玻尔第 8 题题面](https://play.bohrium.com/challenge/challenge-20870c35/guide)。可选 GitHub 附加分使用可匿名访问的作品链接，填入提交根目录的 `GITHUB_URL.txt`。

## 可选核验

`verify-claims plan.json` 复查数字绑定：1 表示绑定错误或数值冲突，2 表示有数字待回看（例如来自文字记录的样本数与观测时间），0 表示干净。逐页结果同时写进 `evidence.json` 的 `numeric_checks`。

`check-artifacts /app/output/v1` 对照成稿、记录与预览：1 排查版本混用或数值冲突，2 回看缺失预览、问答页链接或版面提示，0 全过。`skipped_pages` 出现在 `detail` 里说明这一版有页没建成。

`check-talk plan.json` 只查计划：1 表示计划本身有错（一次列全），2 表示有页超时，0 表示时间预算成立。

## 对照复现

比较基础 Agent 与 Skill Agent 时使用同一份材料、同一任务、同一模型与运行预算，记录工具版本和实际状态。对两边最终稿逐项核对主张来源、错误数值、超时页、问答回看页、导出修正次数和返工次数。稿件、预览与核验清单分别留档，便于复核同一页。正式案例与白板由平台运行。
