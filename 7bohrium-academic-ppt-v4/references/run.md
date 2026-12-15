# 运行与交付

## 环境

脚本采用 Python 3.10+、python-pptx 1.0.2 和 Pillow。PDF 图像裁取可加装 PyMuPDF 1.24.3+，完整契约校验可加装 jsonschema[format-nongpl] 4.22+。核心依赖见根目录 `requirements.txt`。python-pptx 自带基础演示模板及图表工作簿依赖，指定模板时传入实际 PPTX。合成读数和记录随包提供。

在普通环境执行 `python -m pip install -r requirements.txt`。Linux 导出使用已安装的 LibreOffice Impress，可用 `soffice --version` 检查，也可将 `SOFFICE` 指向程序。Windows 可使用已安装的 Microsoft PowerPoint 和 `python -m pip install pywin32`。平台优先使用资源清单中已提供的离线工具、字体和渲染器。在 Linux 上也可用 Poppler 光栅化、提取文本和读取 PDF 字体。可选包安装命令为 `python -m pip install PyMuPDF 'jsonschema[format-nongpl]>=4.22,<5'`。

## 最小示例

从 Skill 根目录运行下列命令。工作目录可写时用 `demo`；在 Harbor 中使用 `/app/work` 和 `/app/output` 下的可写路径，脚本用安装目录中的绝对路径调用。成品目录固定，重复运行到同一目录会被入口归档上一版，不必另建目录；手动单步调用 `build`/`render` 时也不要求目录为空。

```sh
python scripts/deck.py inspect --out layouts.json
python scripts/deck.py build assets/plan.json demo/v1
python scripts/render.py demo/v1/presentation.pptx demo/v1/preview
python scripts/deck.py inspect demo/v1/presentation.pptx --out objects.json
python scripts/deck.py build assets/edit.json demo/v2 --starting-deck demo/v1/presentation.pptx
python scripts/render.py demo/v2/presentation.pptx demo/v2/preview --baseline-pdf demo/v1/preview/slides.pdf
```

**示意输出（合成示例）**。输入为[台架记录](../assets/bench.txt)和[三个测点的原始读数](../assets/readings.csv)。[建稿计划](../assets/plan.json)生成三页带备注的汇报。第 2 页的原生柱状图含两个可编辑的数据系列，A 点为 1.20 和 0.84 m/s²。[修订计划](../assets/edit.json)把第 2 页标题中的加垫条件写明。核对新旧 PNG 的差异框、图表工作簿、未修改页及备注。文件名或样例数值不可用于推断正式案例。

| 产物 | 用途 |
|---|---|
| presentation.pptx | 可编辑幻灯片、图表工作簿和演讲者备注 |
| plan.used.json | 本版执行规格。源路径已解析，可在原环境重跑；移交时重定位外部材料 |
| evidence.json | 输入标识、讲述对象与时间、逐页主张、来源定位、版本哈希、图表行列与对象 ID |
| changes.json | 原稿/新稿哈希、逐页对象与备注差异、原页号和移除页，母版、版式和主题部件前后哈希 |
| run.json | 构建和导出状态、工具版本、实有页数、输入计划哈希和渲染报告位置 |
| preview/slides.pdf、slide-NNN.png、render.json | 从 PPTX 导出的 PDF、逐页预览、实测字体、待复查文本、可选的像素差异区域与版本哈希 |

## 正式结果

一键入口会生成 result.json 草稿。单步组装使用 `python scripts/pack.py --case /input/case.json --folder /app/output --out /app/output/result.json`。打开 pack_report.json，对照原契约补齐文字、未知字段及复杂嵌套结构，最后执行 check-result。用于复现的自建转录表、裁图和版本计划也应随结果可取。保留原始来源位置；若复制或重命名最终文件，同步检查 JSON 引用。记录实际执行命令、失败/修复及必要的人工复核范围。已有基本成稿时即可写部分结果，随后补齐渲染、复核和最终状态。

以下为三页示例在自动检查全部通过时的七字段结果。一键入口将成稿、PDF、逐页预览和全部 JSON 放在输出根目录。上文手动调用 render.py 时使用 preview 子目录，pack.py 会读取 run.json 中的渲染位置。实际生成时读取输入契约的键名、类型、枚举、路径和嵌套结构。

```json
{
  "case_id": "demo-vibration",
  "status": "completed",
  "editable_source": "presentation.pptx",
  "export_artifact": "slides.pdf",
  "content_map": "evidence.json",
  "compliance_checks": "audit.json",
  "exceptions": []
}
```

```sh
python /skills/weekly-skill/scripts/deck.py check-result /input/case.json /app/output/result.json
```

检查器对上述文件字段解析相对路径，核对 PPTX 主部件、PDF 文件头和 JSON 记录。PDF 同目录存在 render.json 时还会核对成稿与导出的哈希，以及报告内的页数。文件缺失或不匹配时 check-result 返回 1。

检查器读取当前案例的 `output_contract`，按 `$schema` 选择 Draft 4、6、7、2019-09 或 2020-12。省略草案时按 2020-12 解释。正式契约使用条目清单时，也可读取 `fields`、`required_fields` 和字段名列表。缺少 jsonschema 的离线环境会使用随包的基础检查器。

退出码 0 表示已执行的检查通过。退出码 1 表示发现确定错误，输出包含字段路径，例如标题长度、数值下限或日期格式不合要求。检查器启用对应草案在本机支持的 format 校验。退出码 2 表示仍有未能核验的约束，例如自定义格式、文字性条款或无法解析的外部引用。带确定错误和待核验项时返回 1。按 stderr 的具体原因核对原始契约，打开结果中引用的文件后再报告完成。

## 接入案例指定的渲染器

先查看实际的 `environment/resources.yaml`，确认转换器如何从 PPTX 生成 PDF。如果清单列出 LibreOffice 或 Windows PowerPoint，可直接使用对应的内置选项。其他有命令行入口的本地转换器，用工作目录里的 JSON 文件提供可执行路径与参数。按平台工具的使用说明填写命令，每个参数各占一个数组元素。下面用 LibreOffice 的真实参数演示配置格式。

```json
{"name":"LibreOffice Impress","argv":["soffice","--headless","--convert-to","pdf:impress_pdf_Export","--outdir","{outdir}","{input}"]}
```

```sh
python scripts/render.py demo/v1/presentation.pptx demo/custom-preview --renderer-config office.json
```

`{input}` 替换为本次 PPTX 的绝对路径。转换器接受输出文件参数时用 `{output}`，接受目录参数时用 `{outdir}`，并在该目录生成与 PPTX 同名的 PDF。脚本在新的临时目录运行导出，检查进程返回值、PDF 格式和页数，再生成 PNG 与字体报告。报告记录配置文件哈希。多轮使用同一配置时，可将 `PPT_RENDERER_CONFIG` 设为配置文件路径，默认的 `auto` 会优先使用它。清单仅列出资源名时，先通过工具帮助确认参数。

## 现场恢复

- 缺图或原表时，先查补充材料和实际附件。若仍缺，保留可核实的陈述，标注缺项及其对页级结论的影响。有曲线图但没有数值表，可引用面板并保留坐标、单位、图注和限制。
- 目标槽不存在、旧文字不符、页数超限时，`build` 会报错并指出相关字段或页码。一页出错时查看 build_errors.json：优先用 `UNFINISHED:` 占位页保留原页序，若无法创建占位页则 `deck_slide` 为空，其余成功页在同目录的 presentation.pptx 中。重新 inspect 当前模板或旧稿，按 `placeholders` 与 `errors` 的报告修订计划后重跑，`placeholders` 为空才算做完。版式的固定标识、字体和位置优先保留；超量细节移到备注。
- 图表出现缺测、非数值或非有限数值时，以类别为单位略去该组配对点，保留原始行号、列名及原值。缺少必需列时该页报错，空表格单元格保留为空。回查源表，并在相应图注和讲稿中说明缺测范围。需要纠正单位、拆分单位列或标注缺测时，在工作区生成转录表，记录原表位置和转换并引用两份文件。
- PDF 与 PPTX 的页数不符时检查隐藏页与导出范围。PowerPoint 自动化或 LibreOffice 不可用时，在平台清单中选择可用的 Office 转换器，重新打开 PDF 并导出逐页 PNG。仍失败时保留 PPTX 和建稿记录，将导出错误写入部分结果。
- 用重复的 `--expect-font` 指定必需字体。核查字体别名、缺字与替换，允许替代时记录所用字体及换行变化。PDF 文字转曲、图内文字或复杂排版可能触发提取误报；以实际预览和可编辑对象共同复核。
- 回退时从原模板或旧版本重新生成到新目录。遇到多版混用，先用 PPTX 哈希匹配导出报告；像素差异只在相同页序、页面尺寸及渲染设置下直接比较。

## 复跑完整样例

[case-example.json](../assets/case-example.json) 使用七字段列表，[case-example-12.json](../assets/case-example-12.json) 用相同字段演示带类型的 JSON Schema。以下命令从本 Skill 根目录运行。`demo/output` 可以已存在：入口在本轮产物准备好后归档旧版。

```sh
python scripts/run_all.py --case assets/case-example.json --plan assets/plan.json --out demo/output --work demo/work
python scripts/deck.py build assets/broken.json demo/broken
python scripts/audit.py --folder demo/broken
```

在具备 Office 转换器和 PDF 检查工具时，首条命令会写三页 PPTX、PDF、PNG、检查记录和 result.json。依赖缺失时看各步骤状态。后两条演示残缺输入：三页中交付第一页，另外两页以 `UNFINISHED:` 占位页保留页序，报告中记录原计划页号与原因。两条命令均返回 2。要复跑首条命令，直接再用同一个 `demo/output` 即可，无需换目录。

单独运行 `python scripts/probe.py --case /input/case.json --out /app/work/probe` 可检查探测结果；若生成 renderer-config.json，可传给 render.py。默认先在案例同级 environment/resources.yaml 中找 office-renderer，再检查本地命令。清单缺失或只列名称时记录缺口。安装 PyYAML 时支持完整 YAML，否则解析 JSON 和简单的名称块、单行命令、JSON 格式 argv。

## 十二页合成示例

```sh
python scripts/deck.py inspect assets/template-example.json --out template-layouts.json
python scripts/run_all.py --case assets/case-example-12.json --plan assets/plan-12.json --out demo/long --work demo/work
```

演示用的 [JSON 规格](../assets/template-example.json) 在内存里创建含两张样板页的 16∶9 模板。计划用十二张新页替换样板页，继承模板部件。第 6 页为可编辑表格，第 7 页为带标签的原生柱状图，第 10 页核对三个差值。真实任务直接给 `template` 指定实际 PPTX。模板中的样板页独有图形不会自动转移。

## 重跑和状态

同一路径可先作为 `starting_deck` 的输入再用于交付。入口暂存新稿，保留无关文件，把带有本工具记录的旧产物移入 `--work` 下唯一的 `archive-*` 目录，最后发布结果文件。单独运行 build 或 render 时，归档在对应输出目录旁。若发现同名但无法识别的文件，先核对路径。不要并发写同一份交付。若本轮完全失败且已有产物，旧版继续保留，诊断另存到 `failed-*`，以终端返回路径为准。

一键流程的单步超时为 300 秒，子进程共用 480 秒预算，预留 30 秒用于组装与复核。超时记为 124。流程返回 0 表示自动检查通过，2 表示需修复或补核，1 表示未能生成整稿或结果文件。计划标识缺失或与案例不一致时，结果沿用案例的标识并记录警告，先核对材料对应关系再改计划重跑。
