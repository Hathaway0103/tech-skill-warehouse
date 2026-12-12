# 运行与交付

## 环境

脚本采用 Python 3.10+、python-pptx 1.0.2、PyMuPDF 1.24.3+ 和 Pillow 10+。安装范围见根目录 `requirements.txt`。python-pptx 的发行包自带基础演示模板及图表工作簿依赖；用户指定模板时传入实际 PPTX。合成读数和记录随包提供。契约检查器复用同系列第 5 题的本地实现，脚本依赖已收进本包。

在普通环境执行 `python -m pip install -r requirements.txt`。Linux 导出使用已安装的 LibreOffice Impress，可用 `soffice --version` 检查，也可将 `SOFFICE` 指向程序。Windows 可使用已安装的 Microsoft PowerPoint 和 `python -m pip install pywin32`。平台优先使用资源清单中已提供的离线工具、字体和渲染器。若 Python 库缺失，可使用现有 Office 自动化或直接编辑 PPTX 副本的 OOXML；保留同样的材料定位和导出核验。

## 最小示例

从 Skill 根目录运行下列命令。工作目录可写时用 `demo`；在 Harbor 中使用 `/app/work` 和 `/app/output` 下的可写路径，脚本用安装目录中的绝对路径调用。每次 build/render 选用新的输出目录。

```sh
python scripts/deck.py inspect --out layouts.json
python scripts/deck.py build assets/plan.json demo/v1
python scripts/render.py demo/v1/deck.pptx demo/v1/preview
python scripts/deck.py inspect demo/v1/deck.pptx --out objects.json
python scripts/deck.py build assets/edit.json demo/v2 --starting-deck demo/v1/deck.pptx
python scripts/render.py demo/v2/deck.pptx demo/v2/preview --baseline-pdf demo/v1/preview/slides.pdf
```

**示意输出（合成示例）**。输入为[台架记录](../assets/bench.txt)和[三个测点的原始读数](../assets/readings.csv)。[建稿计划](../assets/plan.json)生成三页带备注的汇报。第 2 页的原生柱状图含两个可编辑的数据系列，A 点为 1.20 和 0.84 m/s²。[修订计划](../assets/edit.json)把第 2 页标题中的加垫条件写明。核对新旧 PNG 的差异框、图表工作簿、未修改页及备注。文件名或样例数值不可用于推断正式案例。

| 产物 | 用途 |
|---|---|
| deck.pptx | 可编辑幻灯片、图表工作簿和演讲者备注 |
| plan.used.json | 本版执行规格。源路径已解析，可在原环境重跑；移交时重定位外部材料 |
| evidence.json | 输入标识、讲述对象与时间、逐页主张、来源定位、版本哈希、图表行列与对象 ID |
| changes.json | 原稿/新稿哈希、逐页对象与备注差异、原页号和移除页，母版、版式和主题部件前后哈希 |
| run.json | 建稿阶段时间、工具版本、页数和输入计划哈希；后续导出状态见 render.json |
| preview/slides.pdf、slide-NNN.png、render.json | 从 PPTX 导出的 PDF、逐页预览、实测字体、待复查文本、可选的像素差异区域与版本哈希 |

## 正式结果

把运行目录内的成稿、证据和导出件映射到案例指定的输出字段。用于复现的自建转录表、裁图和版本计划也应随结果可取。保留原始来源位置；若复制或重命名最终文件，同步检查 JSON 引用。记录实际执行命令、失败/修复及必要的人工复核范围。已有基本成稿时即可写部分结果，随后补齐渲染、复核和最终状态。

下面仅演示一种宽松契约下的摘要。实际生成时读取输入契约的键名、类型、枚举、路径和嵌套结构。

```json
{"case_id":"demo-vibration","status":"partial","main_result":"已生成三页，待逐页复核。","presentation":"v1/deck.pptx","page_evidence":"v1/evidence.json","version_record":"v1/changes.json","uncertainty":["只有一次配对比较"]}
```

```sh
python /skills/weekly-skill/scripts/deck.py check-result /input/case.json /app/output/result.json
```

退出码 0 表示已执行的契约检查通过，1 表示发现错误，2 表示有未能判断的约束。文字性条款由 Agent 对照原文逐项验收；复杂 JSON Schema 也可用对应版本的验证器检查。执行输出不得填写预测的评测成绩或虚构的基线。

## 现场恢复

- 缺图或原表时，先查补充材料和实际附件。若仍缺，保留可核实的陈述，标注缺项及其对页级结论的影响。有曲线图但没有数值表，可引用面板并保留坐标、单位、图注和限制。
- 目标槽不存在、旧文字不符、页数超限时，`build` 会报错并指出相关字段或页码。重新 inspect 当前模板或旧稿，调整计划。版式的固定标识、字体和位置优先保留；超量细节移到备注。
- 图表数据非有限数值、缺列或行不齐时回查源表。需要纠正单位、拆分单位列或标注缺测时，在工作区生成转录表，记录原表位置和转换并引用两份文件。
- PDF 与 PPTX 的页数不符时检查隐藏页与导出范围。PowerPoint 自动化或 LibreOffice 不可用时，在平台清单中选择可用的 Office 转换器，重新打开 PDF 并导出逐页 PNG。仍失败时保留 PPTX 和建稿记录，将导出错误写入部分结果。
- 用重复的 `--expect-font` 指定必需字体。核查字体别名、缺字与替换，允许替代时记录所用字体及换行变化。PDF 文字转曲、图内文字或复杂排版可能触发提取误报；以实际预览和可编辑对象共同复核。
- 回退时从原模板或旧版本重新生成到新目录。遇到多版混用，先用 PPTX 哈希匹配导出报告；像素差异只在相同页序、页面尺寸及渲染设置下直接比较。
