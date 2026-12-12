# 运行手册

版本 1.0.0。规格编译器、连线图例和装置图元随本 Skill 分发。通用的 SVG 图稿、表格绑定、原图编辑及结果校验沿用同一工作区的 `research-schematic` 实现，已随包复制，可独立运行。

## 环境

脚本使用 Python 3.11 及以上版本。绘图、SVG 修改和结果自查使用标准库。资源中的 JSON、CSV、文本和脚本采用 UTF-8，路径相对于 Skill 根目录。Harbor 中先确认 `environment/resources.yaml` 列出的版本和实际可调用的工具。

| 工具 | 使用条件 | 安装与来源 |
| --- | --- | --- |
| Inkscape | 优先渲染 PDF/PNG，EPS 需要此工具 | 使用平台预装版本，或从 Inkscape 官方发布渠道安装并加入 PATH |
| CairoSVG | 无 Inkscape 时渲染静态 SVG，PNG 的 DPI 元数据需要 Pillow | 通过 PyPI 安装 `python -m pip install CairoSVG Pillow`，系统需提供 Cairo 动态库。Windows 如果 Cairo 已由其他发行版提供，将其动态库所在目录加入进程 PATH |
| PyMuPDF 1.24+ | 解析 PDF 或 SVG 渲染后备，检查 PDF 尺寸、嵌入字体和可选文字 | 平台预装或 `python -m pip install PyMuPDF`。PDF 检查也可用 Poppler 的 pdfinfo、pdffonts 和 pdftotext |
| Pillow | RGB 合成，以及从 PNG 实际转存并检查 TIFF | 平台预装或 `python -m pip install Pillow` |
| 字体 | 从可用字体中选正文与公式字符集兼容的字体 | Linux 在可用时用 `fc-list`、`fc-match`，其他系统用本机字体管理器。常用开源发行字体为 DejaVu Sans 或 Noto Sans CJK；按目标要求选合适的语言字形和字体授权 |

先使用预装工具。运行记录包含实际渲染器版本及 PDF 字体名称。CairoSVG 与 PyMuPDF 对高级滤镜、复杂样式或文字特性的支持有限。比较 SVG 与预览，发现字体代用、异常端点或缺对象时，优先用平台可用的高保真渲染器重新输出。原图中有外部资源时，优先使用原生工具处理或经核对后把提供的图像内嵌。脚本只渲染静态自包含 SVG。

## 合成示例

以 Skill 根目录为当前目录执行。装置与路线来自同一份[水循环合成材料](../assets/demo-source.txt)。

```sh
python scripts/figure.py workflow assets/demo-apparatus.json demo/apparatus.svg --record demo/apparatus.evidence.json --figure-spec demo/apparatus.spec.json
python scripts/figure.py export demo/apparatus.svg demo/apparatus --formats pdf,png --dpi 300 --require-embedded-fonts --flatten-rgb "#FFFFFF"
python scripts/figure.py workflow assets/demo-roadmap.json demo/roadmap.svg --record demo/roadmap.evidence.json
python scripts/figure.py export demo/roadmap.svg demo/roadmap --formats pdf,png --dpi 300 --require-embedded-fonts --flatten-rgb "#FFFFFF"
```

**示意输出**。`apparatus.svg` 显示储液容器、泵、过滤器、收集容器及压力读数通路，旁路由过滤器回到储液容器。`roadmap.svg` 显示准备后并行校准与重复性测试，汇合后判定是否归档或返回校准。PDF 和 PNG 是各自 SVG 的渲染件。`.evidence.json` 含逐对象证据与源图哈希。例如装置回流的 `elements.bypass-return` 记录 `from=filter`、`to=reservoir`、`semantic=return`、`details.from_port=bypass` 和 `details.to_port=return_in`，对应段落 A2。`.export.json` 记录实际导出指标和渲染器。可以用 `build` 按导出的 `.spec.json` 重新生成 SVG。

### 数据映射和原图编辑示例

输入 [操作材料](../assets/example-source.txt) 和 [测量表](../assets/example.csv) 是合成示例。以 Skill 根目录为当前目录执行以下命令。示例中第 B 组 10 分钟无观测，保留空值并断开折线。

```sh
python scripts/figure.py build assets/example.json demo/workflow.svg --record demo/evidence.json
python scripts/figure.py inspect demo/workflow.svg
python scripts/figure.py edit demo/workflow.svg assets/example-edit.json demo/workflow-edited.svg --record demo/changes.json
python scripts/figure.py export demo/workflow-edited.svg demo/workflow-edited --formats pdf,png --dpi 300 --require-embedded-fonts --flatten-rgb "#FFFFFF"
```

**示意输出**。生成 `workflow.svg`、`workflow-edited.svg`、`workflow-edited.pdf` 和 `workflow-edited.png`。图 A 含区室与两段物流方向，图 B 的坐标、颜色、标记与数据行相连。编辑回执有一项文字修订，其他对象 ID 保留。PNG 应约为 2126 × 1240 像素，舍入随渲染器略有变化。 `workflow-edited.export.json` 记录真实文件哈希、尺寸、DPI、字体和检查状态。

## Harbor 正式运行

1. 读取原始案例的 `case_id`、`output_contract` 和 `task.md`。通过实际附件列出输入标识和版本。原文件无版本号时可以记录文件 SHA-256。证据定位使用输入材料的实际文件名和位置。
2. 图稿规格和中间转换写至 `/app/work`。最终可编辑图稿、导出件、证据索引、编辑记录及检查报告写至 `/app/output`。写规格时，指向真实源表的路径可为绝对路径。若需要用户重绘，可把可移植规格和必要的数据副本写入输出，记录副本到实际源文件的对应关系。
3. 将真实文件和证据按原字段组织到 `/app/output/result.json`。原约定中的路径以其要求为准，自定义字段仅在允许时添加。查验每个结果中引用的产物实际存在且可以打开。
4. 运行以下校验。该命令检查 case_id、必填字段、类型、枚举、常量、对象和数组子项，并支持根约定内的 JSON Pointer 引用及 `allOf`、`anyOf`、`oneOf`。

```sh
python /skills/weekly-skill/scripts/figure.py check-result /input/case.json /app/output/result.json
```

退出码 0 表示已检查的约束通过，1 表示有确定错误，2 表示现有约束通过但有项目须另行核对。未支持的关键字、外部引用、循环引用或无法判定的分支会列出结果路径和约定位置。带嵌套资源和自定义方言的约定可用对应 JSON Schema 验证器复核。按原约定核对自由文本要求、科学性和文件存在性。

参赛时将目录内的 `SKILL.md` 及必要资源放入 `/app/submission` 根。资源上限为 50 个 UTF-8 文本文件，每个 500 KB，合计 2 MB。平台负责加载 Skill、运行固定案例并生成对照。若作品已公开发布，将本题作品的实际链接放在提交根的 `GITHUB_URL.txt` 第一行，按需用第二行标注相对路径。规则以[官方题目](https://play.bohrium.com/challenge/challenge-9034312d)为准。

## 自查和故障定位

- 查看实际 PDF/PNG 的文字、标记、箭头端点和图面边缘。参照材料按对象逐一勾核方向、抑制、区室、单位、数值、分类、图例和必要的面板编号。原图编辑应对照未授权改动，包括纹理、图例、层次和基准线。
- PDF 尺寸以实际页面为准，PNG DPI 来自 pHYs 物理像素元数据。PDF 检查记录真实字体名、嵌入状态和字体族比较。比较时识别子集名前缀与常见字重后缀，不同字体族即使有相近字形也会分别记录。SVG 直接声明的具体首选字体族会自动与 PDF 对照。混合通用字体、复杂样式表和字体简写时，按源图和题面用 `--expect-font "字体族"` 明确声明，可重复指定。用 `--require-embedded-fonts` 要求嵌入，并在字体身份不匹配或无法确认时报告失败。通用 `sans-serif` 的字体身份状态为 `not_requested`，报告仍列出实际字体。
- PNG/TIFF 会记录像素通道及透明能力。输出带 alpha 的文件时报告告警。`--require-rgb` 核查输出为三通道 RGB，无 alpha 或透明色标记。`--flatten-rgb "#FFFFFF"` 用给定底色合成，并复核实际 PNG/TIFF 的通道、尺寸与 DPI。ICC 色彩管理、CMYK、PDF/X 或 EPS 字体要求按目标单独核对；PDF 色彩空间未验证时标为 `not_verified`。核对线宽时按 SVG 线宽乘以画布毫米/用户单位比例转换，检查变换及期刊最小值。
- 脚本普通运行错误会以非零退出。导出报告分别保留成功产物和失败原因，部分导出时也会写报告。修正缺失路径、表头、字体或引用后重跑，分别核对路径与哈希，避免引用前一版本文件。若不同格式由原生工具导出，记录所用命令和实测参数。
- `build` 遇到分类对不上、非法数值、未知来源、错误区室或重复 ID 会明确报错。重新确认原材料与规格，不通过补值、取绝对值或删类别绕过检查。来源无法确认时可先交付已核对的图面，把未解决项和受影响对象写入结果。

维护时先改事实数据或图稿规格，再重绘并重新验收。涉及局部改稿则基于原图修订，保留源版本和变更定位。新增的运行环境依赖需要在此登记。
