# 运行说明 · 1.2.0

## 环境和路径

从 Skill 根目录运行示例，所有文本为 UTF-8。平台安装根目录为 `/skills/weekly-skill`，可以从任意目录用脚本绝对路径运行。JSON 中的来源和数据表路径相对于该 JSON 所在目录解析，也支持绝对路径。纯绘图、原图编辑和契约检查使用 Python 3.11+ 标准库；脚本已随包提供。通用 SVG、表格绑定、原图编辑与导出代码复用本工作区的第 1 题科研示意图工具，本版增加四要素的可见标签、来源文件校验和渲染文字检查。

优先用平台已有软件。在 Skill 根目录执行 `python -m pip install -r requirements.txt` 即可从 PyPI 安装示例导出所需的依赖。版本范围见[依赖清单](../requirements.txt)。build、inspect、edit 和 check-result 只用标准库。导出优先选择 PATH 中的 Inkscape，其次为 CairoSVG（需要系统 Cairo），再其次为 PyMuPDF。PyMuPDF 可以独立渲染基础 SVG，并用于 PDF 尺寸、字体和文字边界检查。缺少 PyMuPDF 时可用 Poppler 的 pdfinfo、pdffonts、pdftotext 辅助检查。RGB 合成、TIFF 写出以及 CairoSVG 路径的 PNG 分辨率元数据均使用 Pillow。EPS 导出需要 Inkscape。字体应覆盖原文所用字符，Linux 可用 fc-match 核对所选字体。

## 最小调用示例

输入为[合成实验记录](../assets/example-source.txt)、[照度表](../assets/example.csv)及[单页规格](../assets/example.json)。数据描述同一 LED 在有、无扩散片时的五处屏上读数。指定任务的原材料应另建规格。第一次调用可从以下命令开始。

```sh
python scripts/figure.py build assets/example.json demo/abstract.svg --record demo/evidence.json
python scripts/figure.py export demo/abstract.svg demo/abstract --formats pdf,png --dpi 300 --require-embedded-fonts --flatten-rgb "#FFFFFF"
```

**示意输出（合成示例）**。abstract.svg 中可独立选择扩散片、屏、文字、曲线与数据点。结果图中屏中心裸光源读数为 95 lx，加扩散片后为 56 lx，分别对应 example.csv 的第 4 行。证据文件的 story 给出每个陈述的图元和来源，elements 指向具体对象，data_mapping 记录系列与数据行，sources 含定位与文件 SHA-256。导出产生单页 200 × 112 mm PDF、约 2362 × 1323 像素的 300 dpi PNG，以及 abstract.export.json。实际像素会随渲染器舍入。

按[合成修订请求](../assets/example-edit.json)修改左侧标签，从原 SVG 开始。

```sh
python scripts/figure.py inspect demo/abstract.svg
python scripts/figure.py edit demo/abstract.svg assets/example-edit.json demo/revised.svg --record demo/changes.json
python scripts/figure.py export demo/revised.svg demo/revised --formats pdf,png --dpi 300 --require-embedded-fonts --flatten-rgb "#FFFFFF"
```

示例修订将 LED 改为 LED source。changes.json 含原稿和修订稿哈希、保留与变动的 ID、操作路径、修订指令来源和前后值。正式改稿时保留原图证据，并用变更记录更新受影响的陈述、图例和数值映射。

## 膜区室与分布的合成示例

下面两条命令一次生成包括膜、三份跨膜指示物、跨界路径、带比较括号的对数箱线图和热图的单页摘要。[规格](../assets/compartment.json)与[R1、R2 文字材料](../assets/membrane-source.txt)分别给出布局与证据。读数均为合成值。

```sh
python scripts/figure.py build assets/compartment.json demo/compartment.svg --record demo/compartment.evidence.json
python scripts/figure.py export demo/compartment.svg demo/compartment --formats pdf,png --dpi 300 --require-embedded-fonts --flatten-rgb "#FFFFFF"
```

示意输出中，内外中位数分别为 22 和 5，外侧最后一个时间点显示 NA。复核时从图中选择 `summary-plot.box2`，在 data_mapping 中找到源行与 median 列；选择 `trace`，在 elements 中查看声明的膜与实际交点。改动源表后可重建所有相关数据标记；题目指定的原图局部修订仍从原 SVG 开始。

## 复核、恢复与交付

- build 需要本地可读的来源文件。原任务中的聊天材料可按原文存成工作文件并记录输入标识。对无法获取的证据，引用实际收到的任务说明以定位缺口，在 uncertainties 写出缺少什么、影响哪些陈述。存在版本标识或旧哈希时一并填写。脚本会拒绝与当前文件不符的哈希。文件校验不能判断证据是否支持结论，需按原文复核。
- 调整版面后可以用同一份规格和数据重建 SVG。复用时一并保存规格、可分发的数据及相对路径。改稿优先根据上一版 SVG 和本次修订要求处理。
- 导出程序记录实际渲染器和检查结果。PDF 检查可报告越出页面的文字、替代字符以及最小实测字号；字体转曲或提取能力不足时，仍需在预览中逐字核对。透明背景或其他色彩要求按案例调整参数。特定字体用可重复的 `--expect-font`，印刷色彩空间、ICC 配置等按目标工具另外查验。导出失效检查 errors 和 warnings，修复依赖、路径、字体或超限画幅，再以新前缀重导。旧文件可能仍在磁盘上，引用本次报告实际列出的文件并对照 SHA-256。
- 依据案例契约组织 result.json。原字段限制额外键时，将更细的证据存到允许引用的伴随文件。在案例输出区运行检查，随后打开所有实际文件。

```sh
python /skills/weekly-skill/scripts/figure.py check-result /input/case.json /app/output/result.json
```

契约检查退出码 0 表示已检项目符合，1 表示确定错误，2 表示校验未完成，须核对列出的约束后再判断是否通过。文本性约定须逐条对照；完整 JSON Schema 可用对应版本验证器复核。成功标准以本案例指定的任务、输出与科学依据为准。

正式提交将 SKILL.md 及资源放在提交根路径，平台将其安装后在固定案例上运行。正式输出保存在案例输出区。公开发布本题作品后，可按题面在提交根目录 GITHUB_URL.txt 的第一行填写可匿名访问的实际 GitHub 作品链接。[官方指南](https://play.bohrium.com/challenge/graphical-abstract-7030fff2/guide)
