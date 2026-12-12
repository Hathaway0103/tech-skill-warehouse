# 运行与页级计划

## 环境和最小调用

需要 Python 3.10+，依赖见根目录 `requirements.txt`。优先使用案例环境预装工具，本地可运行 `python -m pip install -r requirements.txt`。导出可用 LibreOffice Impress（可执行文件在 PATH 或通过 SOFFICE 指定），或 Windows 桌面 PowerPoint 配合 `pywin32`。Linux 字体可用 `fc-list`、`fc-match` 检查，记录实际匹配及 PDF 使用的字族。所有脚本随包提供。以下在 Skill 根目录执行，目录名可替换成绝对路径。

```sh
python examples/make_inputs.py example
python scripts/adapt.py inspect example/source.pptx example/source-index.json
python scripts/adapt.py inspect example/target.pptx example/layouts.json
python scripts/adapt.py build example/plan.json example/v1
python scripts/render.py example/v1/deck.pptx example/v1/preview
```

示例生成器提供合成的原稿、目标模板、记录及完整计划。示意输出为三页 PPTX，第 2 页含 Fig. 1 的原生图表，数据 0.8 和 0.3 K 可在内嵌工作簿修改。预览目录含 `slides.pdf`、每页 PNG 和 `render.json`。示例用于验证接口。实际任务从论文、原稿与模板编制独立计划。

平台运行时把命令中的脚本替换为安装绝对路径，输入指向原件，在 /app/work 写计划和分版输出。按案例路径复制最终产物（含逐页偏差记录）到 /app/output。在该目录下填好结果后执行以下检查。

```sh
python /skills/weekly-skill/scripts/adapt.py check-result /input/case.json /app/output/result.json
```

退出 0 表示可解析字段通过，1 表示不匹配，2 表示有需要按原契约判读的约束。脚本接受 JSON Schema 或字段清单，默认从案例顶层读取 output_contract。首跑时对照实际 case.json 与 task.md 确认契约位置。若契约嵌套或单独提供，将原契约原样提取为 JSON 文件，在同一命令末尾追加 --contract /app/work/original-contract.json。case_id 始终从原案例读取。平台给出特定格式时遵循原契约，结果草稿中的键仅作起点。报告中的文档内路径以其所在目录解释，计划输入路径以原计划所在目录解释。外部复跑时将 `plan.json` 放回输入旁边，或修改其中的相对路径。

## 计划接口

| 字段 | 取值和使用方式 |
|---|---|
| case_id, template | 复制案例标识并指明目标 PPTX。程序从该模板包开始，移除其中的样例页面。 |
| starting_deck | 有原稿时传其真实路径，检查所有非空源对象的去向。仅论文和模板时省略。 |
| sources | 证据键映射到 `{"file":"paper.pdf","locator":"p. 6, Fig. 2b","sha256":"…"}`。摘要可省略。对 CSV 写行、列和单位，对原稿写页码和对象 ID。 |
| slide_count, pages | 按任务填写页数；pages 的数组顺序就是演讲顺序。 |
| pages[] | master 默认 0，layout 为该母版中的版式下标，均从 0 起。role、claim、refs、notes、objects 必填，uncertainty 为不确定性列表。 |
| objects[] | 用 slot 指目标版式占位符 idx；手工框则用英寸 box=[x,y,w,h] 并写 reason。refs 可覆盖页级来源。from=[原稿页码,对象ID] 把迁移或重建关联至旧对象，页码从 1 起。一个源对象可分到多页。 |
| omitted | 数组，每项含 from 和 reason，登记有意删除的旧对象。空内容占位符自动跳过。复核原稿备注、页脚、隐藏页、过渡及动画对讲述的影响，并在计划中处理。 |

| kind | 具体操作 |
|---|---|
| copy | 使用 from 指定的对象。文本复制段落及行内上下标、粗斜体。图片按可见裁切范围等比装入。表格保留合并单元格和样式，按比例调整行列。常规独立内嵌 XLSX 图表复制图表 XML 和工作簿。局部显式图表或表格样式可能需据目标模板重建。 |
| text | 提供 text。优先让占位符继承主题，显式样式可用 font、pt、color（六位 RGB）、bold。font 同时设置 Latin、东亚和复杂文种字体，可用 cs_font 为阿拉伯文等单独指定字族。 |
| picture | file 指可读取的位图；PDF 图额外提供 pdf_page（从 1 起）与可选 clip_pt=[x0,y0,x1,y1]（PyMuPDF 页坐标，单位 pt）。记录原图来源。矢量图可先用环境工具按投影尺寸转图，保留源文件及转换说明。 |
| chart | 从 csv 读取 category、series，chart 支持 column、bar、line，unit 指数值轴的名称和单位。保留数据行与内嵌工作簿。 |
| table | 从 csv 读取 columns 数组，生成可编辑单元格。CSV 默认 UTF-8、逗号分隔，可设 delimiter。 |

建稿失败的错误包含页码或未映射对象 ID。对缺槽、越界框和已占槽位先修计划；若输入为 POTX、旧式 PPT、外链图表或特殊 Office 对象，使用环境中可读该格式的办公软件转为副本或依源重建，登记转换、受影响页与可编辑性损失。公式或科学图不能可靠重建时，保留原件和可解释的部分交付。带页内超链接、动画或节导航的模板需单独检查这些联系。批量换版后逐页检查模板使用的日期、页脚和页码，布局的特殊占位符可能需显式添加或补写页码。

## 渲染和偏差处理

自动渲染优先使用案例指定的转换器，其次使用可发现的 LibreOffice，Windows 上还可调用已安装的桌面 PowerPoint。Linux 评测环境按随案 resources.yaml 选择转换器或 LibreOffice。本示例的两次导出相差一个像素，比较时先看 render.json 的 renderer 和每页 pixel_size。平台提供独立转换器时，可用 `--renderer-config config.json`，其中 argv 是实际转换器命令的参数数组，使用 {input}、{output} 或 {outdir} 占位。可重复传入 `--expect-font 字族` 检查整册 PDF 字体清单。支持思源黑体、思源宋体、仿宋、楷体等常用中英文字族别名；指定地区版本可传 PDF 中的英文族名，如 Source Han Sans SC。换字的影响还需逐页对照。以相同页序、尺寸和渲染器比较两次修订时，可加 `--baseline-pdf 上版.pdf` 查看像素差异范围。

检查每页的 text_to_review、text_box_review 和 warnings，再看 PNG。PDF 文字层可能把项目符号、公式或合字与正文分拆；以实际对应位置裁图核验。图片清晰度、遮挡、轴标签、局部字体替换和科学解释需逐页目视判断。字号过小先改短文句或重排布局；缺字体按案例允许的替代族重新渲染，并记录替换和页码。渲染不可用时保留可编辑件和报错，以 partial 状态返回。后续版本用新的输出目录。

交付 evidence.json 中的逐页来源与对象映射，changes.json 中的输入与成稿版本，preview/render.json 中的实际渲染器与 PDF 摘要，以及 Agent 按页记录的偏差和处置。参考 `examples/make_inputs.py` 中的原生图表与计划维护新对象类型；升级 python-pptx 时复跑示例，核对占位符关系、工作簿和真实渲染。
