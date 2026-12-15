# 运行手册

## 环境

脚本使用 Python 3.11 及以上版本。绘图、SVG 修改和字段清单校验使用 Python 标准库。资源中的 JSON、CSV、文本和脚本采用 UTF-8，路径相对于 Skill 根目录。Harbor 中先确认 `environment/resources.yaml` 列出的版本和实际可调用的工具。

| 工具 | 使用条件 | 安装与来源 |
| --- | --- | --- |
| Inkscape | 优先渲染 PDF/PNG，EPS 需要此工具 | 使用平台预装版本，或从 Inkscape 官方发布渠道安装并加入 PATH |
| CairoSVG | 无 Inkscape 时渲染静态 SVG，PNG 的 DPI 元数据需要 Pillow | 通过 PyPI 安装 `python -m pip install CairoSVG Pillow`，系统需提供 Cairo 动态库。Windows 如果 Cairo 已由其他发行版提供，将其动态库所在目录加入进程 PATH |
| PyMuPDF 1.24+ | 解析 PDF 或 SVG 渲染后备，检查 PDF 尺寸、嵌入字体和可选文字 | 平台预装或 `python -m pip install PyMuPDF`。PDF 检查也可用 Poppler 的 pdfinfo、pdffonts 和 pdftotext |
| Pillow | 从 PNG 实际转存并检查 TIFF | 平台预装或 `python -m pip install Pillow` |
| 字体 | 从可用字体中选正文与公式字符集兼容的字体 | Linux 在可用时用 `fc-list`、`fc-match`，其他系统用本机字体管理器。常用开源发行字体为 DejaVu Sans 或 Noto Sans CJK；按目标要求选合适的语言字形和字体授权 |

先使用预装工具。运行记录包含实际渲染器版本及 PDF 字体名称。CairoSVG 与 PyMuPDF 对高级滤镜、复杂样式或文字特性的支持有限。比较 SVG 与预览，发现字体代用、异常端点或缺对象时，优先用平台可用的高保真渲染器重新输出。原图中有外部资源时，优先使用原生工具处理或经核对后把提供的图像内嵌。脚本只渲染静态自包含 SVG。

## 最小调用示例与示意输出

提交包只含 UTF-8 资源。以下 demo 文件由 [SKILL.md](../SKILL.md) 中的命令在本地生成。运行时改用工作区和输出路径。PDF 字体以导出回执 outputs.pdf.fonts 中记录的实际字体为准。

从 Skill 根目录执行 SKILL.md 中的四条示例命令。assets/example-levels.csv 绑定两个蛋白节点的颜色。输入文件 assets/example-source.txt 描述合成的受体反馈模型，assets/example.csv 提供四个合成测量。输出图左侧依次显示胞外信号、跨膜受体、胞质蛋白 A 与 B。B 指回受体的虚线 T 端表示推测性抑制，A 与 B 之间的无向线表示结合。右侧是按实际边生成的图例与源表折线。修改后 Protein A 显示为 Protein A1。该名称修订来自示例材料末行。

示例原文将 `Signal L` 描述为胞外信号，具体分子类别待定。因此 `demo/evidence.json` 的 `warnings` 中会出现节点 `L` 的 `functional role only` 提示，实体记录中的 `normalized_type` 为 `null`。这是本示例的预期输出。

demo/evidence.json 中 eBR 对应 B 到 R，引用 s4。demo/changes.json 给出修改前后文本和原图版本。demo/revised.svg 保留独立的可选文字。demo/revised.pdf 和 demo/revised.png 为真实导出，200 mm 宽、300 DPI 对应约 2362 像素宽，舍入随渲染器而异。实际测量见 demo/revised.export.json。同一材料更改后再绘图，请先更新对应规格和版本。示例仅说明接口。

## Harbor 正式运行

1. 读取原始案例的 `case_id`、`output_contract` 和 `task.md`。通过实际附件列出输入标识和版本。原文件无版本号时可以记录文件 SHA-256。证据定位使用输入材料的实际文件名和位置。
2. 图稿规格和中间转换写至 `/app/work`。最终可编辑图稿、导出件、证据索引、编辑记录及检查报告写至 `/app/output`。写规格时，指向真实源表的路径可为绝对路径。若需要用户重绘，可把可移植规格和必要的数据副本写入输出，记录副本到实际源文件的对应关系。
3. 将真实文件和证据按原字段组织到 `/app/output/result.json`。原约定中的路径以其要求为准，自定义字段仅在允许时添加。查验每个结果中引用的产物实际存在且可以打开。
4. 可用以下命令核对 `case_id` 和输出契约。字段清单由脚本直接检查。安装 `jsonschema>=4.18` 后，标准 JSON Schema 的分支与本地引用也由程序校验。另按原工单核对自由文本要求，逐项查证图中科学陈述，并打开结果引用的文件，确认路径有效。

```sh
python /skills/weekly-skill/scripts/figure.py check-result /input/case.json /app/output/result.json
```

## 自查和故障定位

- 查看实际 PDF/PNG 的文字、标记、箭头端点和图面边缘。参照材料按对象逐一勾核方向、抑制、区室、单位、数值、分类、图例和必要的面板编号。原图编辑应对照未授权改动，包括纹理、图例、层次和基准线。
- PDF 尺寸由实际页面测量，嵌入状况按字体对象检查，PNG DPI 来自 pHYs 物理像素元数据。用 `--require-embedded-fonts` 把无法核实或存在未嵌入字体当作失败项。JPEG/TIFF 通道数、ICC 色彩管理、CMYK、PDF/X 或 EPS 字体要求须单独按期刊规格检查。此程序报告可实测指标；PDF 色彩空间未验证时标为 `not_verified`。核对线宽时按 SVG 线宽乘以画布毫米/用户单位比例转换，检查变换及期刊最小值。
- 脚本普通运行错误会以非零退出。导出失败时每条原因同时打到 stderr，回执的 `renderers` 记录 Inkscape、CairoSVG、PyMuPDF、Pillow 的实际可用状态。无渲染器时 SVG 本身仍可作为交付物，PDF/PNG 记入 errors 并在结果里说明。导出报告分别保留成功产物和失败原因，部分导出时也会写报告。修正缺失路径、表头、字体或引用后重跑，分别核对路径与哈希，避免引用前一版本文件。若不同格式由原生工具导出，记录所用命令和实测参数。
- `build` 遇到分类对不上、非法数值、未知来源、错误区室或重复 ID 会明确报错。重新确认原材料与规格，不通过补值、取绝对值或删类别绕过检查。来源无法确认时可先交付已核对的图面，把未解决项和受影响对象写入结果。`sources` 可以写成以 id 为键的对象，也可以写成带 `id` 的数组，两种都归一为对象；写成别的类型时得到一行错误（指出是哪个 spec、期望什么形状），不会抛回溯。

维护时先改事实数据或图稿规格，再重绘并重新验收。涉及局部改稿则基于原图修订，保留源版本和变更定位。新增的运行环境依赖需要在此登记。

## 自测、中文与契约依赖

执行 python scripts/selftest.py，程序在临时目录中复制示例、重绘、局部编辑、导出并测试错误输入及三种视觉通道。正式图以本案材料和输出契约为准。核查渲染器和字体可查看导出回执与实际 PDF/PNG。环境里一个 SVG 渲染器都没有时，自测仍然通过：它只跳过 PDF/PNG 断言，改为核查「无渲染器必须响亮失败」，并打印 `no SVG renderer installed`；此时交付 SVG 并在结果里说明缺哪一步。在环境允许安装时，可执行 `python -m pip install "PyMuPDF>=1.24" "jsonschema>=4.18"`。离线环境优先使用预装工具或可用的本地 wheel。基础绘图和表格连接使用 Python 标准库。

## 可选的审计与契约草稿

可以直接按案例字段填写结果。需要额外核对时，以下命令可分别使用。没有审计或导出回执时省略相应参数。编辑后将 --svg 和 --evidence 分别指向修订 SVG 和同次 changes.json，另保留原始对象证据。

```sh
python scripts/figure.py audit /app/output/evidence.json /app/output/audit.json
python scripts/figure.py result --case /input/case.json --out /app/output/result.json --svg /app/output/figure.svg --evidence /app/output/evidence.json --export /app/output/figure.export.json --audit /app/output/audit.json
```


- audit 生成四组带对象 ID 的检查项。unverified 收录身份待核及拟议关系，missing_evidence 收录缺失引用、缺失定位或无法匹配的文本引文，contradictions 收录可检测冲突，suggestions 收录定位和排版复核提示。检查清单可能为空，科学性仍需核对原文。edit 的变更回执只覆盖修订操作，原图应另存证据。
- result 根据实际 case_id 和顶层必填字段生成草稿，识别 svg、figure、pdf、png、sources、evidence、changes、data_mapping、export、audit、status 和 uncertainties。传入的路径按原样记录。SVG 需匹配证据回执的 SHA-256，导出文件需匹配导出回执。假说、可选标准 ID 缺失和页码需人工核对等提示不单独触发 partial。证据缺失、明确冲突或导出不完整时标记 partial。草稿默认使用 success，状态枚举仅支持 completed 而不支持 success 时使用 completed。按实际工单复核状态、证据内容和所有必需格式。
- 未能自动提供的必填字段先置 null，列入 _unfilled 并返回非零。检查 stderr，按原契约补齐、移除 _unfilled，再跑 check-result。字段清单、required 与简单 allOf 可直接组装。含引用、复杂条件或自由文本的契约需要逐项核读。check-result 校验结构和值，无法替代原文件与图面的核读。

默认或显式设置 font 为 auto 时，程序按生成的标签检测中日韩字符，通过 fc-list 检索字体字库覆盖，优先选 Noto Sans CJK SC、Noto Sans SC 或微软雅黑。原图和显式字体按原设定渲染。含中日韩文字时先检查导出 PDF 中对应字符及次数；有 PyMuPDF 时还排除缺字字形编号。PDF 出现缺字时可用 PyMuPDF 重新渲染并复查。PNG/TIFF 从核查过的 PDF 栅格化，使用 PyMuPDF 或 pdftoppm。回执 cjk 提供检查数量和字符，期刊指定字体族时，以 outputs.pdf.fonts 中实测的字体名称和嵌入状态为准，逐项对照要求。复杂布局、隐藏文本、印章中转曲的文字及指定字形外观需要复核实际预览。

check-result 支持 properties 为字段名列表的简写形式，包括带 required=false 的可选项。标准 JSON Schema 使用 jsonschema 4.18+ 校验分支与本地引用。显式声明 $schema 或 json_schema 时按标准契约解释。必填字段缺失、标准契约本身无效、引用无法解析时，命令返回非零退出码并指出原因。结合原案规定核对语义和最终路径。

## 按工单验证 v4

安装后可运行 `python scripts/selftest.py`。回归用例包括无坐标分支与反馈、不同关系在目标端的区分、按源表绘制非对称置信区间与比较括号，以及含裁剪和嵌套文字的原图局部修改。正式绘图以本案原文和源表为依据，先交付可重绘的实际面板，再处理导出检查中的问题。遇到自动布局走线过密，可只覆盖受影响边的折点和标签，或固定少数节点的位置。
