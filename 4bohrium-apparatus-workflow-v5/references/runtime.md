# 运行手册

版本 v5。规格编译器、连线图例和装置图元随本 Skill 分发。通用的 SVG 图稿、表格绑定、原图编辑及结果校验源自 `research-schematic`，可独立运行。

## 环境

脚本使用 Python 3.11 及以上版本。绘图、SVG 修改和结果自查使用标准库。资源中的 JSON、CSV、文本和脚本采用 UTF-8，路径相对于 Skill 根目录。Harbor 中先确认 `environment/resources.yaml` 列出的版本和实际可调用的工具。

| 工具 | 使用条件 | 安装与来源 |
| --- | --- | --- |
| Inkscape | 优先渲染 PDF/PNG，EPS 需要此工具 | 使用平台预装版本，或从 Inkscape 官方发布渠道安装并加入 PATH |
| CairoSVG | 无 Inkscape 时渲染静态 SVG，PNG 的 DPI 元数据需要 Pillow | 通过 PyPI 安装 `python -m pip install CairoSVG Pillow`，系统需提供 Cairo 动态库。Windows 如果 Cairo 已由其他发行版提供，将其动态库所在目录加入进程 PATH |
| PyMuPDF 1.24+ | 解析 PDF 或 SVG 渲染后备，检查 PDF 尺寸、嵌入字体和可选文字 | 平台预装或 `python -m pip install PyMuPDF`。PDF 检查也可用 Poppler 的 pdfinfo、pdffonts 和 pdftotext |
| 内置 `svgbridge` | 三种渲染器均不可用时导出基本矢量图的 PDF 和 RGB PNG | 使用 Python 标准库及本机覆盖所需字符的 TrueType 字体。缺字、字体要求无法核验或遇到不支持的 SVG 样式时，在报告中记录失败。 |
| Pillow | RGB 合成，以及从 PNG 实际转存并检查 TIFF | 平台预装或 `python -m pip install Pillow` |
| 字体 | 从可用字体中选正文与公式字符集兼容的字体 | Linux 在可用时用 `fc-list`、`fc-match`，其他系统用本机字体管理器。常用开源发行字体为 DejaVu Sans 或 Noto Sans CJK；按目标要求选合适的语言字形和字体授权 |

先使用预装工具。运行记录包含实际渲染器版本及 PDF 字体名称。CairoSVG 与 PyMuPDF 对高级滤镜、复杂样式或文字特性的支持有限。比较 SVG 与预览，发现字体代用、异常端点或缺对象时，优先用平台可用的高保真渲染器重新输出。原图中有外部资源时，优先使用原生工具处理或经核对后把提供的图像内嵌。脚本只渲染静态自包含 SVG。

## 合成示例

以 Skill 根目录为当前目录执行。装置与路线来自同一份[水循环合成材料](../assets/demo-source.txt)。

```sh
python scripts/figure.py workflow assets/demo-apparatus.json demo/apparatus.svg --record demo/apparatus.evidence.json --figure-spec demo/apparatus.spec.json
python scripts/figure.py export demo/apparatus.svg demo/apparatus --formats pdf,png --dpi 300 --require-embedded-fonts --flatten-rgb "#FFFFFF"
python scripts/figure.py audit-figure demo/apparatus.svg demo/apparatus.evidence.json demo/apparatus.export.json --dpi 300 --width-mm 190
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

### 混排、机制与保留原件的批量示例

在 Skill 根目录使用空的 demo 工作目录。以下命令使用合成输入，路径可改到可写工作区。

```sh
python scripts/figure.py workflow assets/demo-detail.json demo/detail.svg --record demo/detail.evidence.json --figure-spec demo/detail.expanded.json
python scripts/figure.py build assets/demo-pathway.json demo/path.svg --record demo/path.evidence.json
python scripts/figure.py build assets/example.json demo/original.svg --record demo/original.evidence.json
python scripts/figure.py inspect demo/original.svg > demo/original-index.json
python - <<'PY'
from pathlib import Path
import json
def read(path):
    return json.loads(Path(path).read_bytes())
d = Path("demo/jobs")
d.mkdir(parents=True, exist_ok=True)
def save(name, obj):
    (d/name).write_text(json.dumps(obj), encoding="utf-8")
save("route.spec.json", read("assets/demo-roadmap.json"))
edit = read("assets/example-edit.json")
edit.update(source_svg="../original.svg", input_sha256=read("demo/original-index.json")["sha256"])
save("revision.spec.json", edit)
save("case.json", {"case_id":"synthetic", "output_contract":{"type":"object",
    "properties":{"case_id":{"type":"string"},"figures":{"type":"array","items":{"type":"object",
    "properties":{"svg_path":{"type":"string"},"pdf_path":{"type":"string"},"png_path":{"type":"string"}},
    "required":["svg_path","pdf_path","png_path"]}}},"required":["case_id","figures"]}})
PY
python scripts/figure.py fullcase demo/jobs demo/out --formats pdf,png --dpi 300 --require-embedded-fonts --flatten-rgb '#FFFFFF'
python scripts/figure.py check-result demo/jobs/case.json demo/out/result.json --artifact revision.svg --artifact route.pdf --artifact route.png
```

**示意输出**。detail 中的局部放大指向同一安装点，图例和曲线并存。path 中反馈 T 端落在 SOS。demo/out 中有 route 和 revision 两套 SVG、PDF、PNG。编辑回执记录 vessel 与其祖先组发生改变，layer-data 结构保留。原始图表数据映射保存在原证据中，正式改图时附原映射和实际改动，数据有变则重新核对受影响的行列。该示例契约只演示路径映射。

## Harbor 正式运行

以下命令在一次调用中执行生成、导出和核验。默认按规格识别 `workflow` 或 `build`，加 `--source` 时使用 `edit`。各图可使用不同的 `--name`、`--formats`、`--dpi` 和页面要求。SVG、证据、导出记录以及 `.run.json` 使用同一文件名前缀。运行状态 `rendered` 表示文件自动检查通过，最终案例状态由原约定和人工复核决定。退出码 2 表示契约待补、图稿失败或导出未通过，按 delivery 清单确认哪些文件已保留。退出码 1 表示输入或命令错误等。用同一前缀修订时，脚本检查上次记录中的文件哈希。若手工修改过成图，可另取前缀保留两个版本。

```sh
python /skills/weekly-skill/scripts/figure.py fullcase /app/work/figure.json /app/output --name figure --formats pdf,png --dpi 300 --require-embedded-fonts --flatten-rgb '#FFFFFF'
```

1. 读取原始案例的 `case_id`、`output_contract` 和 `task.md`。通过实际附件列出输入标识和版本。原文件无版本号时可以记录文件 SHA-256。证据定位使用输入材料的实际文件名和位置。目录中每个编辑规格的 `source_svg` 指向独立原件，`--source` 仅用于单图。不同导出参数时逐图运行 fullcase 到同一输出目录，分别指定 `--name`，不传 `--case`，最后用 draft-result 和多个 `--run` 汇总。
2. 图稿规格和中间转换写至 `/app/work`。最终可编辑图稿、导出件、证据索引、编辑记录及检查报告写至 `/app/output`。写规格时，指向真实源表的路径可为绝对路径。若需要用户重绘，可把可移植规格和必要的数据副本写入输出，记录副本到实际源文件的对应关系。
3. 将真实文件和证据按原字段组织到 `/app/output/result.json`。原约定中的路径以其要求为准，自定义字段仅在允许时添加。查验每个结果中引用的产物实际存在且可以打开。
4. 运行以下校验。`audit-figure` 读取 `build` 或 `workflow` 产生的证据表，也接受 `edit` 产生的修改回执。将每幅图的 PDF/PNG 放在 SVG 同目录。自编 SVG 时，可按脚本生成的证据表格式填写对象 ID、`refs`、`sources` 和实际 SVG 的 SHA-256。`--width-mm`、`--height-mm`、`--dpi` 填题面给出的数值。`check-result` 按原契约检查 case_id、字段类型与枚举，可重复用 `--artifact` 检查相对于 `result.json` 的必交文件路径。先从原题提取路径，再将实际交付路径传给脚本。

```sh
python /skills/weekly-skill/scripts/figure.py audit-figure /app/output/figure.svg /app/output/evidence.json /app/output/figure.export.json --dpi 300
python /skills/weekly-skill/scripts/figure.py check-result /input/case.json /app/output/result.json --artifact figure.svg --artifact figure.pdf --artifact figure.png
```

退出码 0 表示已检查的约束通过，1 表示有确定错误，2 表示现有约束通过但有项目须另行核对。未支持的关键字、外部引用、循环引用或无法判定的分支会列出结果路径和约定位置。带嵌套资源和自定义方言的约定可用对应 JSON Schema 验证器复核。按原约定核对自由文本要求、科学性和文件存在性。

参赛时将目录内的 `SKILL.md` 及必要资源放入 `/app/submission` 根。资源上限为 50 个 UTF-8 文本文件，每个 500 KB，合计 2 MB。平台负责加载 Skill、运行固定案例并生成对照。若作品已公开发布，将本题作品的实际链接放在提交根的 `GITHUB_URL.txt` 第一行，按需用第二行标注相对路径。规则以[官方题目](https://play.bohrium.com/challenge/challenge-9034312d)为准。

校验包括数组数量上下限 `minItems/maxItems` 和字符串字符数上下限 `minLength/maxLength`。即使数量正确也要按图名查缺项，按证据验证内容。仅有字段列表或 required 时，草稿同样提取已知同名事实，未指定结构的对象保留完整事实，最终按工单整理。

### 生成结果草稿

可用一个命令处理合用导出设置的多幅图。目录内放 `spec.json` 或命名为 `<图名>.spec.json` 的若干规格，图名用作输出文件前缀。表路径相对各自的规格文件。给出 `--case` 或在输入目录放 `case.json`，脚本会同时写 `case-evidence.json` 和 `result.json`。采用原稿的改图可单独调用 `fullcase --source 原图.svg`。

```sh
python /skills/weekly-skill/scripts/figure.py fullcase /app/work/figures /app/output --case /input/case.json --formats pdf,png --dpi 300
```

结果草稿根据契约中声明的字段和类型填入已核验的事实。常用字段包括 `case_id`、`figures`、`svg`/`pdf`/`png`、`<格式>_path`、`<格式>_sha256`、`export_checks`、`case_evidence` 和 `missing_formats`。文件对象可映射到 `path`、`sha256` 与 `bytes`。合并证据按图名保存完整逐图回执，局部来源 ID 保持在所属图内。状态枚举中如有 `needs_review`、`incomplete`、`partial` 或 `draft` 等草稿状态，使用已声明的对应值。其他状态值和自由文本按任务人工填写。未识别的契约字段可显式映射。保留已有 `result.json` 时使用新输出目录，确认可重生成草稿时使用 `--replace-result`。

批量输入的每个规格都会有一条 `case-evidence.json` 的 `delivery` 记录，含已验收文件、未验收格式和原因。契约声明 `missing_figures` 时，草稿可填写未生成 SVG 的图名。尺寸或其他导出检查失败的文件留作排查，在 `rejected_exports` 中标记，其路径不会被自动填为已交付。`check-result` 同时检查已有的逐图记录，规格失败或格式未验收时返回 2，即使 JSON 字段符合契约。另按原任务核对图名，覆盖尚未写成规格的要求。

简单案例可以直接按约定写 `result.json`。多图案例可先将实际 `output_contract` 的字段结构写入 `/app/work/result-template.json`，然后用 `$from` 映射重复的事实。下例的字段仅供演示，字段名、层级和状态值均按实际约定填写。路径使用 JSON Pointer，从 `#/runs/<name>` 开始，可映射 `artifacts`、`sources`、`evidence/elements`、`evidence/changes`、`evidence/data_mapping`、`uncertainties`、`missing_formats` 或 `problems`。单个 `artifacts/<kind>` 包含 `path`、`sha256` 和字节数，导出格式另含 `metrics`。

```json
{
  "status": "partial",
  "figures": [{"svg": {"$from": "#/runs/figure/artifacts/svg/path"},
               "sha256": {"$from": "#/runs/figure/artifacts/svg/sha256"},
               "sources": {"$from": "#/runs/figure/sources"}}],
  "missing_exports": {"$from": "#/runs/figure/missing_formats"}
}
```

```sh
python /skills/weekly-skill/scripts/figure.py draft-result /input/case.json /app/work/result-template.json /app/output/result.json --run /app/output/figure.run.json
```

每幅图增加一个 `--run`。也可以在目录式 `fullcase` 中直接加 `--result-template`。脚本读取原 `case_id`，验证文件存在及哈希，再填入可定位的数据并校验契约。映射缺失或契约有待复核时会写出已能填写的字段、返回 2 并列出对应路径。按报告补全必填字段或采用题面允许的部分交付格式，复核自由文本、状态和事实后再运行 `check-result`。

## 可复现的检查与能力边界

`workflow` 把实体、端口、关系、流程顺序和来源写入同一个规格。SVG 和证据回执可按对象 ID 对照，同类连线与图例共用编码。直接使用通用绘图库时，也可以手动建立这些关联。这里由脚本生成并核验结构与文件，材料所支持的科学结论和版面质量仍需依据原件及实图确认。

下表用随包合成样例复核。每项从原样例复制到同目录的工作副本，运行原示例命令，重新选择输出前缀。平台双方的模型请求数、耗时和得分由平台实际运行记录。

| 改动 | 命令与预期结果 |
| --- | --- |
| 在 `demo-apparatus.json` 的 `water-feed` 连线把目标端口改为 `unknown` | `fullcase` 拒绝未声明端口，退出 1。 |
| 在任一装置连线上将 `refs` 改为 `["missing"]` | `fullcase` 拒绝未声明来源，退出 1。 |
| 在 `demo-roadmap.json` 将结束步骤编号改为 `0` | `fullcase` 拒绝编号逆序的主序列，退出 1。 |
| 将 `audit-figure` 的 `--dpi` 改为 `600`，检查实际 300 dpi 的样例 | 报告分辨率不符，退出 1。 |
| 在导出后改动或替换报告所列的 PDF，再执行 `draft-result` | 哈希核验发现版本不一致，退出 1。 |

## 自查和故障定位

- 查看实际 PDF/PNG 的文字、标记、箭头端点和图面边缘。参照材料按对象逐一勾核方向、抑制、区室、单位、数值、分类、图例和必要的面板编号。原图编辑应对照未授权改动，包括纹理、图例、层次和基准线。
- SVG 只有 `viewBox` 或百分比宽高时，导出副本采用源图提供的绝对边及其宽高比。两边均未指定绝对尺寸时按 96 CSS px/in 推算，报告记录 `size_basis: "viewBox"`。指定物理尺寸的任务应先落实到源图。核验 PDF 实际页宽高后，再以原任务约束确认通过。
- PDF 尺寸以实际页面为准，PNG DPI 来自 pHYs 物理像素元数据。PDF 检查记录真实字体名、嵌入状态和字体族比较。比较时识别子集名前缀与常见字重后缀，不同字体族即使有相近字形也会分别记录。SVG 直接声明的具体首选字体族会自动与 PDF 对照。混合通用字体、复杂样式表和字体简写时，按源图和题面用 `--expect-font "字体族"` 明确声明，可重复指定。用 `--require-embedded-fonts` 要求嵌入，并在字体身份不匹配或无法确认时报告失败。通用 `sans-serif` 的字体身份状态为 `not_requested`，报告仍列出实际字体。
- PNG/TIFF 会记录像素通道及透明能力。输出带 alpha 的文件时报告告警。`--require-rgb` 核查输出为三通道 RGB，无 alpha 或透明色标记。`--flatten-rgb "#FFFFFF"` 用给定底色合成，并复核实际 PNG/TIFF 的通道、尺寸与 DPI。ICC 色彩管理、CMYK、PDF/X 或 EPS 字体要求按目标单独核对；PDF 色彩空间未验证时标为 `not_verified`。核对线宽时按 SVG 线宽乘以画布毫米/用户单位比例转换，检查变换及期刊最小值。
- 脚本普通运行错误会以非零退出。导出报告分别保留成功产物和失败原因，部分导出时也会写报告。修正缺失路径、表头、字体或引用后重跑，分别核对路径与哈希，避免引用前一版本文件。若不同格式由原生工具导出，记录所用命令和实测参数。
- `build` 遇到分类对不上、非法数值、未知来源、错误区室或重复 ID 会明确报错。重新确认原材料与规格，不通过补值、取绝对值或删类别绕过检查。来源无法确认时可先交付已核对的图面，把未解决项和受影响对象写入结果。

维护时先改事实数据或图稿规格，再重绘并重新验收。涉及局部改稿则基于原图修订，保留源版本和变更定位。新增的运行环境依赖需要在此登记。
