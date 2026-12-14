---
name: bio-pathway-diagram
description: 根据原始论文、图注、源表或已有图稿绘制和局部修订生物机制图与通路图，核对实体身份、相互作用方向、跨膜定位、证据强度及图例，交付可编辑 SVG、PDF/PNG 和可定位的来源记录。
---

# 生物机制与通路图绘制

用于从机制材料出图、按源表补绘面板、按修订要求编辑既有图稿。文字到生物学事实的提取由调用本 Skill 的 Agent 完成。脚本接收经核对的 JSON，负责关系符号、定位检查、图例、源表绘图、局部修改和导出。

## 读取实际工单

在 Harbor 读取 `/input/case.json`、`/input/task.md`、附件及 `environment/resources.yaml`。保留原始 case_id、output_contract、工单所指版本、目标面板及尺寸。Skill 位于 `/skills/weekly-skill`，中间件写入 `/app/work`，交付件写入 `/app/output`。在其他环境下使用用户指定路径。

绘制工单点名的图时，先查指定的一手生物学材料。打开原论文页、图注和相应补充资料，交叉核对面板字母、物种、细胞类型、组织与条件。PDF 可先取带布局的文本，再渲染目标页核对上下标、端点和空间关系。任务要求的数据图先查实际源表、工作表、列名、单位和缺失定义。记录各项证据的文件名、版本或哈希及定位。若只提供图像，标明读图精度与受限项。

先按工单列出要交的文件和面板。每个面板选用下面对应的入口，将各面板的事实定位保存在同一份来源清单。先生成实际案例的初稿并检查渲染。更换环境或排查导出问题时可运行 `python scripts/selftest.py`。PyMuPDF 1.24+ 可用来检查字符并栅格化已核对的 PDF。

| 工单 | 实际输入与执行入口 | 交付前对读 |
| --- | --- | --- |
| 新绘机制 | 从原文摘出“条件、起点、动作、终点、证据”，声明区室，优先用 `pathway` 和顶层 `"layout":"auto"`。可省略坐标、图例位置和画布尺寸；`target_pt`（默认 7）决定自动布局按多大字号排布。 | 核读每条边的方向、端点、假说状态和定位，检查分支、回路、文字遮挡。 |
| 数据重绘 | 用 `build` 的 charts 直接绑定实际 CSV/TSV。每个系列用 error 声明原材料报告的统计量和列；用 comparisons 把标注绑定到实际比较的两个数据点。见[图稿规格](references/figure-model.md)。 | 对照源行核对中心、上下端点、单位、组别和标注文案。 |
| 原图勘误 | 对原始 SVG 运行 `inspect`；用 `edit` 和精确 ID/tspan 路径修订。可给补丁加 source_sha256，给操作加 expect_before。 | 对照单项变更，检查未涉及的对象、变换、嵌套文本和裁剪，重导出。 |

## 提取与分面

先依照[证据提取手册](references/extraction.md)把每条主张绑定到原文、图注或表格行。核查物种、分子类别、状态和区室，保留研究条件与反例。脚本只检查显式约束和部分常见冲突。

需要合图时参照 [panels.json](assets/panels.json)。顶层共用 sources，机制面板与数据面板分别定义。可用 entity_legend 生成实体形状图例，按连续测量值着色时声明线性色标。重新打开合成图核对字母、最终字号和标注位置。

## 从材料生成图稿

1. 为每个实体建立独立 ID，记录显示名、实体类别、物种、来源、区室与状态；有依据时记录标准标识和别名。基因标签按期刊惯例斜体（`gene` 类型自动斜体），修饰位点用 `{sup}…{/sup}` 写成上标，蛋白正体。区分同名基因与蛋白、游离组分与复合物、同一实体在不同区室或修饰前后的实例。只有材料支持时才合并实体。
2. 将每条机制陈述拆为两端、作用、方向、适用条件和证据。结合或相关性用无向连接，抑制用 T 端。修饰动作与后续功能作用分别取证。对明确提出的假说，保留原作用端点，附加虚线。原文未给方向且不能确定为无向关系时，把两端和缺失信息写入 uncertainties。相互矛盾的结果按条件分面或保留双侧来源。
3. 按材料声明区室、膜带和实体归属。自动布局根据区室间的作用方向排序，沿流向分行。重现指定版面时可用原有手工坐标。跨膜受体横跨膜带；转运分别画出起止区室内的实体实例；反馈边沿外侧设置折点。对并行支路、复合物成员与多底物反应分别保留分支、包含或过程节点。证据未限定空间位置时使用无区室布局。
4. 以 [示例规格](assets/example.json) 为起点，按[通路字段](references/pathway.md)填写真实案例。用下列命令生成图稿和对象证据。复核警告、图例与源材料。按数值改变节点颜色、大小或边宽时，使用 encodings 绑定实际表行。多底物反应使用 process、substrate、product 与 catalyze。通路之外的表格和自定义图元见[图稿规格](references/figure-model.md)。对于程序未覆盖的图型，用可用的原生绘图程序输出可编辑文件并记录图元到源行列的映射。标签、数据和色标须可重绘。
5. 有原图且要求局部编辑时，先运行 inspect，按原对象 ID 或子元素路径制作补丁，另存修订版并生成 changes.json。保持未涉及的图层和对象，逐项比较修改前后内容及渲染。原生 Office、draw.io 等源文件按原格式修订，同时输出真实预览。只有位图时可保留底图加独立矢量层，说明可编辑范围。

以下命令在 Skill 根目录执行，路径按工单替换。示例可直接运行。

```sh
python scripts/figure.py pathway assets/example.json demo/pathway.svg --record demo/evidence.json
python scripts/figure.py inspect demo/pathway.svg
python scripts/figure.py edit demo/pathway.svg assets/example-edit.json demo/revised.svg --record demo/changes.json
python scripts/figure.py export demo/revised.svg demo/revised --formats pdf,png --dpi 300
```

## 审计与结果草稿

用下列命令核对最终版本。路径对应同一次绘图，编辑后使用修订 SVG 和相匹配的变更回执，同时保留原始对象证据。交付字段及状态遵循真实工单。没有导出回执时省略 --export。运行目录、字段缺失和失败处置见[运行手册](references/runtime.md)。

```sh
python scripts/figure.py audit /app/output/evidence.json /app/output/audit.json
python scripts/figure.py result --case /input/case.json --out /app/output/result.json --svg /app/output/figure.svg --evidence /app/output/evidence.json --export /app/output/figure.export.json --audit /app/output/audit.json
```

## 交付与复核

打开导出的 PDF/PNG，与原始材料逐项对读名称、端点、方向、膜定位、图例、单位与数据点。确认修改标签后可以重导出。核对画布边界、实际像素及 DPI、字体代用或嵌入、最小线宽与工单目标。检查回执中 errors、warnings 和 notes，修正问题后重跑。字体嵌入有硬性要求时使用 --require-embedded-fonts。导出失败时命令把每条原因打到 stderr 并以非零退出，回执的 `renderers` 记录实际可用的渲染器；无渲染器时 SVG 源文件仍然有效。

将原始 case_id、全部 output_contract 字段、输入版本、实际文件路径、来源索引、修改与导出记录写入 /app/output/result.json。状态与键名服从案例原约定。区分材料缺失、证据无法判定和工具失败，记录受影响对象及已经完成的部分。有实物即可先保存，再补充其余交付件。运行 `python scripts/figure.py check-result /input/case.json /app/output/result.json`，对不能自动检查的科学语义和契约字段逐项对照。真实对照增益由平台测定。

版本 v3。依赖、安装、示意输出和故障定位见[运行手册](references/runtime.md)。
