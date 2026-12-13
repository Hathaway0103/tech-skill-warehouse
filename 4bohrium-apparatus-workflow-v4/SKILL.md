---
name: 4bohrium-apparatus-workflow
description: 根据实验方法、装置清单、研究方案、原论文、数据表或现有图稿绘制与修订实验装置图、工艺流程图、科研技术路线图、生物通路图和定量图。适用于需要核对部件与端口、物料方向、分支回流、阶段依赖、通路激活抑制、区室包含、图例或导出规格，并交付可编辑 SVG、真实 PDF/PNG 和逐项证据的任务。覆盖玻尔第 4 题。
metadata:
  version: "v4"
---

# 实验装置图与技术路线图

## 读取与核对

1. 在 Harbor 先读 `/input/task.md`、`/input/case.json` 和实际附件，保留原 `case_id`、完整 `output_contract`、目标文件名与导出要求。按工单原文定位判定新绘、表格驱动重绘或局部编辑，登记输入文件名及指定版本。有原图时记录目标图号、面板或 SVG 对象 ID。
2. 先在 `/app/work` 写「实体—关系—流向/步骤」清单。给每个实体分配稳定 ID，列出每条关系的两端、类型、方向或顺序、介质或条件和 `refs`。在 `sources` 为每个引用记录文件名和可回查位置，例如 PDF 页及图号/面板、正文段落、表格行列、CSV 行和列名或 SVG 对象 ID。逐项回读，避免用整篇论文的引用代替精确位置。
3. 装置图逐项核对部件身份、编号、数量、入口/出口与介质、物流与能量方向、测量或传感支路、分流、回流、废料出口，以及条件、原数值和单位。工艺图同时核对各工序的进出物和分支条件。给上述每项记录原文定位。见[装置、工艺和路线核对表](references/apparatus-workflow-evidence.md)。
4. 路线图逐阶段登记原编号、目标、方法、输入和输出，再逐边核对依赖、并行、汇合、判定及回退触发条件。节点与关系分别引用对应材料位置，原编号和条件按材料填写。
5. 对比原名、编号、状态、区室和来源位置。区分同名不同物、同一物在不同状态或区室的实例、游离组分与复合物。材料支持合并时记录对应的两处定位，并用同一稳定 ID 表示。
6. 将冲突陈述连同两侧原文位置写入 `uncertainties`。材料未报告的接口、方向、条件或数值也写入该字段，注明受影响对象与已查位置。可以保留已确认的部件或阶段。只有证据充分的关系才加入主图。涉及可定位的生物关系时同时核对[面板与来源对应表](references/biological-evidence.md)。
7. 定量图绑定真实 CSV/TSV 列并核对行、列、单位和缺失定义，区分空白、零、低于检测限和缺失。XLSX 把使用的工作表导出为工作 CSV，在证据中保留原文件、工作表、行列与 CSV 的对应关系。
8. PDF 先查指定页的正文、图和图注。扫描件先渲染指定页再 OCR，回看原页逐项核对上下标、希腊字母、正负号、单位和面板号。证据定位到原 PDF 页及具体面板或文字位置。

## 快速通道

1. 确认题面指定的图面、文件名、尺寸、格式和状态枚举。
2. 按[读取与核对](#读取与核对)建立带原文定位的事实清单。
3. **先判图型再选命令**，这是全流程唯一需要判断的分叉：

   | 材料描述的是 | 命令 | 规格要点 | 照抄样例 |
   | --- | --- | --- | --- |
   | 装置、管路、部件接口、物料/能量流向 | `workflow` | `connections.semantic` ∈ material/return/signal/power/assembly/sequence/feedback | `assets/demo-apparatus.json` |
   | 研究阶段、里程碑、并行、汇合、回退 | `workflow` | 同上；阶段顺序用 sequence，回退用 feedback | `assets/demo-roadmap.json` |
   | 分子、基因、蛋白、通路、激活/抑制、区室包含 | `build` | `edges.kind` ∈ activate/inhibit/reversible/inferred/association；区室用 `regions` 加节点 `parent` | `assets/demo-pathway.json` |
   | 数值表、CSV 列、柱/线/散点 | `build` | `charts` 绑 `x_column` 与 `series[].column`；缺失值写 `missing:"gap"` 才会断线 | `assets/example.json` |

   一张图同时含装置区和数据图时用 `build` 一次画完，`regions`、`nodes`、`charts` 可以共存于同一份规格。
   `workflow` 表达不了激活、抑制和区室，遇到这三类关系必须转 `build`。判不准时读[判图型速查](references/routing.md)。
4. 先写**最小可渲染规格**——核心实体加主关系——出一版 SVG，对着实图确认拓扑和方向，再补支路、图例和标注。宁可先有一版正确的主干，也不要为求全而没有交付件。
5. 把规格和源数据表放在 `/app/work/figures`，按[验收](#验收)生成导出件、合并证据和 `result.json` 草稿。
6. 每案例以 18 次请求为工作目标。优先确保每例都有可核验的 SVG、真实导出件和 `result.json`，再润色重试。平台预算 64 请求、900 秒、每响应 16,384 tokens。

```sh
python /skills/weekly-skill/scripts/figure.py workflow /app/work/figures/spec.json /app/work/preview.svg --record /app/work/preview.evidence.json
python /skills/weekly-skill/scripts/figure.py build /app/work/figures/spec.json /app/work/preview.svg --record /app/work/preview.evidence.json
```

## 工作流细节

- **按用途布图。** 装置图以核心装置为锚点，呈现实际存在的输入、输出、处理和测量路径。路线图从研究输入经阶段目标与方法走到明确产出，标出并行、汇合、判定和有据可查的回退。生物通路按受体—换能—级联—反馈排布，用区室表达膜、胞质或细胞器包含。需要空间形态或局部剖面时使用 `build` 或自行编写分层 SVG，保留对象 ID、可编辑标签及图例。
- **选对关系语义。** 激活用 `activate`（实心箭头），抑制用 `inhibit`（T 形端），可逆交换或结合用 `reversible`（两端开口），相关用 `association`（无端）。只有来源支持的间接或推断关系才用 `inferred`（虚线），并在证据中记录限制。
- **保留原件。** 局部 SVG 改稿用 `inspect` 找目标 ID 或 `tspan`，用 `edit` 修改副本。核对目标变化、原稿哈希及未改图层。其他原生文件用对应编辑工具。栅格原图记录可编辑范围。
- **按需查阅。** 装置与路线用[流程规格](references/workflow.md)，通路、定量图和局部编辑用[图稿规格](references/figure-model.md)。命名规则、多图运行和特殊契约映射见[运行手册](references/runtime.md)。

## 验收

目录模式识别 `spec.json` 和 `<图名>.spec.json`，文件前缀取自各规格名。用工单要求替换示例格式与 DPI。契约字段需要显式映射时使用 `--result-template` 和 `$from`。见[结果草稿示例](references/runtime.md#生成结果草稿)。

```sh
python /skills/weekly-skill/scripts/figure.py fullcase /app/work/figures /app/output --case /input/case.json --formats pdf,png --dpi 300
python /skills/weekly-skill/scripts/figure.py check-result /input/case.json /app/output/result.json
```

- **六类要素。** 按本例约定检查科学实体、空间关系、数据编码、图例与标注、可编辑源图、真实导出件。逐边回查箭头起止、端口、时序和条件。把数据列、分类、单位和图例编码对照原表及结果。适用性由本例约定和实际图意确定。
- **每例交付。** 对照原约定逐件确认可编辑 SVG、要求的 PDF/PNG、证据或修改记录以及 `result.json`。同一图的渲染件和证据绑定同一版源图。部分交付时逐项列出缺件、原因和已有文件。
- **实物交付**。打开真实渲染件，确认中文与符号、回流端点、文字布局、留白和图例。核对页面尺寸、有效 DPI、字体与颜色。用题面的格式和规格替换命令里的示例值。`audit-figure` 核对 SVG 对象 ID、证据引用、SVG/导出件哈希及可选尺寸/DPI。用 `check-result --artifact` 逐个检查约定要求且已声明交付的相对路径，并按题面复核工具未覆盖的字段。
- **完成状态**。解析成功、导出成功只代表对应环节。图稿、必交字段、证据和导出规格都验证后，才使用题面允许的完成状态。材料缺失、材料存在但无法判定、命令失败分别按原约定记录，附问题对象和受影响产物。将自动检查与实际做过的人工复核记录到约定允许的位置。

## 异常时如何交付

- 无 Inkscape、CairoSVG 或 PyMuPDF 时，内置渲染器可从基本 SVG 生成 PDF 和 PNG，依赖本机字体。预览出现异常时，按[运行手册](references/runtime.md)核对 SVG 特性和字体覆盖。仍无法出图时保留 SVG、证据及 `result.json`，按契约填部分状态和缺失格式。
- 若路由出错，检查端口并调整 `via`。复杂空间布局可用标明尺度限制的简化拓扑，保留有证据支持的方向与连接。若图面溢出，先增加 grid 间距、改排槽位或换行，再从预览复查。
- 若文件哈希不符或后来编辑了 SVG，从当前源图重新渲染并生成新回执。若 `fullcase` 返回 2，检查终端的 `review:` 提示，补齐 `result.json` 草稿中待填的契约字段。若提示有生成或验收问题，查看 `case-evidence.json` 的 `delivery`，逐图核对原因与未验收格式。导出存在但验收失败时，不将该格式写成已交付。
- 每案例交付清单包括 `result.json`、可编辑 SVG、题面指定的 PDF/PNG、来源证据及适用的修改记录。受材料或运行条件阻塞时，先保住 SVG、已有证据和 `result.json`，逐项写明缺件、原因和影响。
