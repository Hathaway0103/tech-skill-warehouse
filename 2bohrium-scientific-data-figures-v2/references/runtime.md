# 调用、复核与交付

## 环境

运行版本为 1.1.0，使用 Python 3.11 或更新版本。优先使用案例环境的预装包，缺少时按 [requirements.txt](../requirements.txt) 安装。Matplotlib、NumPy 和 Pillow 用于生成主图与核验位图。PyMuPDF 用于 PDF 取证、内部检查和后备预览。openpyxl 用于读取工作表，lxml 用于保留原 SVG 结构的编辑，jsonschema 用于完整的 Schema 校验。解包后可用 `python -B -m unittest discover -s tests -v` 复验。

Matplotlib 自带的 DejaVu Sans 适合拉丁字母、数字和常用数学符号。本题评测环境的中文标签优先试用 `Noto Sans CJK JP`。其他环境可用已安装的 `Noto Sans SC`、思源黑体或微软雅黑等字体。Linux 可用 `fc-list :lang=zh family` 查找，再用 Matplotlib 的 `findfont(FontProperties(family=["Noto Sans CJK JP"]), fallback_to_default=False)` 确认字体族名。程序会在已解析的字体之后加上可用的中文后备字体。中英混排时，避免把 `Droid Sans Fallback` 作为唯一或主要字体，它缺少一些常用拉丁字母和数字。

查看实际渲染和缺字警告，确认中文、拉丁字母、数字和数学符号都能显示。按字体许可和目标要求验证 PDF 字体嵌入。SVG 保留文字，编辑电脑需安装相应字体。正文中的上下标可用 Unicode 并验证字形。复杂公式由可用的原生排版工具进行，用可编辑对象和实际渲染验收。

编辑已有 SVG 时优先使用 PATH 上的 Inkscape 生成 PDF，其次使用可用的 Chromium、Chrome 或 Edge。两者均不可用时由 PyMuPDF 渲染，审计报告会主动提示可能发生字体替换。程序以 PDF 生成 PNG。使用后备渲染器时，实际比对字体、字形、标注位置、裁切、蒙版和滤镜。浏览器打印可能让 PDF 页面尺寸在毫米小数位上发生舍入，按实际报告确认。PDF 页尺寸和字体记录来自实际导出；PDF 色彩空间报告默认为未核验。若投稿要求特定 ICC、CMYK、TIFF 通道、PDF/X 或 EPS，使用目标支持的转换工具，实测文件和色彩输出意图，记录转换工具和参数。默认 TIFF 为未压缩的 PNG 同通道像素归档。

## 合成示例

在 Skill 根目录运行。时间曲线记录为 `assets/example-series.csv`，热图输入为 `assets/example-matrix.csv`。示例为人工合成的工艺测量数据。

```sh
python -m pip install -r requirements.txt
python -B scripts/figure.py build assets/example.json demo/baseline --bundle-data
python -B scripts/figure.py restyle demo/baseline assets/example-restyle.json demo/revised --bundle-data
python -B scripts/figure.py inspect-svg demo/revised/figure.svg
python -B scripts/figure.py edit-svg demo/revised/figure.svg assets/example-svg-edit.json demo/svg-edited
```

**示意输出。** A 面板显示均值和 SD 误差线，Accelerated 的 20 min 测量缺失，曲线在该处断开。B 面板用同一色标显示各条件下的相对响应，斜线格表示没有数值。修订将画布宽度改为 175 mm、将 PNG 和 TIFF 提高到 450 DPI，数据映射指纹保持一致。SVG 的定点编辑改写 B 面板横轴术语，保留输入 SVG 的层次和位置，另生成真实 PNG、PDF 及改动报告。

每次运行给出一个新的输出目录，同名时追加 `_v2` 等后缀。样例含已知缺值，成图和审计仍会保留，程序返回 2。退出码 0 表示自动阶段完成，1 表示失败需排查。`--bundle-data` 把原数据副本和校验和纳入可重绘成品。省略该参数时，导出的规格引用原输入位置。`figure.spec.json` 是重绘规格，`figure.audit.json` 是实测记录。`figure.svg` 可以在 Inkscape 或兼容矢量工具中按组编辑。`figure.pdf`、`figure.png` 供检查或作为目标交付。`figure.tiff` 在请求时生成。改现有 SVG 时，审计回执保留对象定位、原值和新值，源数据证据另按实际材料建立。审计中的 `human_visual_review:pending` 表示实际视觉复核仍由执行者完成并记录。

## 双向核验

1. 在 SVG 编辑器中按 ID 定位图元，也可在 `figure.audit.json` 的 `marks` 中查找。以示例的 `kinetics-s1-r2` 为例，审计应该显示 x=0、y=1.6 和源表第 2 行的列定位。其误差线子对象记录 1.4 与 1.8 端点，单位沿用 y 轴。
2. 从 `by_source_cell.series["2:3"]` 查回一个源单元格的对象列表。键是原始行号和 1 起始列号。再与 SVG ID、原始数值和实际成图互验。
3. 对比两个版本的 `data_sha256`、源文件 SHA-256 和改动回执。用图面对照原版，从标注、范围、轴比例、系列顺序、颜色、缺失显示和各面板构图逐项确认。图块映射以实际源字段与图面为准。重算统计检验只在任务明确要求且方法有来源时开展。
4. 查看 `exports` 中的实际尺寸、DPI、字体、图像类型、通道和哈希。重开真实 PNG/PDF 查文本覆盖、视觉分组、中文缺字、误差帽和标注边距。热图的色标与 vmin/vmax 一并核对。

## Harbor 输出检查

读取原始材料和 `/input/case.json` 后，依据实际 `output_contract` 在 `/app/output/result.json` 填写回执。记录每件文件的实际路径、输入标识和版本、核心证据、成图状态与不确定性。除非合同要求其它路径，临时转换放 `/app/work`，最终文件放 `/app/output` 的独立子目录。工具可用于检查原始 `case_id` 和已识别的 JSON Schema 或字段列表。

```sh
python -B /skills/weekly-skill/scripts/figure.py check-result /input/case.json /app/output/result.json
```

先用 `init-result CASE OUT` 写案例草稿，可用 `--snapshot PATH` 留出原始合同快照。运行 `build --result OUT/result.json` 可向已初始化的兼容 `files` 路径数组追加实物，其他合同字段按实际任务填写。用 `verify 图件目录` 校验已保存证据和文件。

PDF 附件可用 `prep INPUT.pdf OUT --page 1` 提取页面图、带 bbox 的文本、候选标签和候选表。默认处理前 5 页。核对候选表后再取数，保留证据中的页号和单元格位置。在扫描页上使用可用的 OCR 或人工读原件。

人工复核合同里的自然语言要求及结果引用的文件是否存在、可打开、内容与证据一致。耗时或材料不足时，优先保留已复核图面，逐项记录缺失的输入、可观察但无法判定的内容和实际运行失败。
