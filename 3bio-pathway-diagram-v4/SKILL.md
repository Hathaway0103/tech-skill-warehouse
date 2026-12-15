---
name: bio-pathway-diagram
description: 根据原始论文、图注、源表或已有图稿绘制和局部修订生物机制图与通路图，核对实体身份、作用方向、跨膜定位、证据强度和图例，交付可编辑 SVG、PDF/PNG 与对象来源记录。
---

# 生物机制与通路图绘制 v4

先读工单、原文和实际附件。在 Harbor 中读取 `/input/case.json`、`/input/task.md`，核对 `environment/resources.yaml` 中可用工具。Skill 位于 `/skills/weekly-skill`，中间文件写入 `/app/work`，交付件写入 `/app/output`。本地使用用户指定目录。

列出目标版本、面板、尺寸和必交文件。按工单选择入口，优先产出真实案例的可编辑初稿。示例只演示语法。

| 工单 | 做法 | 复核重点 |
| --- | --- | --- |
| 新绘机制 | 对读原文、图注和补充材料。用 [pathway](references/pathway.md) 和 `"layout":"auto"`，按原图阅读顺序声明区室，省略坐标即可。 | 核对实体、条件、箭头两端、反馈、膜带、图例及遮挡。默认正文字号目标 8 pt。 |
| 源表重绘 | 用 [build](references/figure-model.md) 的 charts 绑定 CSV/TSV。用 error 读取已报告的误差，用 comparisons 绑定实际比较点。数值映射到通路时使用 encodings。 | 核对工作表、列名、单位、组别、数据行、缺失值和误差定义。只标注材料报告的比较结果。 |
| 原图勘误 | 先 inspect 原 SVG，再按 ID 或 tspan 路径 edit。用 source_sha256 锁定版本，用 expect_before 核对原值，另存修订版。 | 对照 changes.json 和修改前后预览，保留未涉及对象、变换和裁剪。其他可编辑格式使用对应原生工具，只有位图时说明可编辑范围。 |

为实体、作用和数据分别记录 refs，指向实际文件及页码、面板或行列。区分物种、基因与蛋白、成员与复合物、修饰状态及所在区室。跨膜受体用 membrane，转运保留两处实例。只在来源支持时合并实体或填写标准 ID。[提取示例](references/extraction.md)列出常见歧义。

结合或关联用无向线，抑制用 T 端。区分修饰与激活，假说用 `certainty:"proposed"` 保留作用端点并加虚线。未知方向写入 uncertainties。反应使用 process 与 substrate、product、catalyze。按需使用 transcribe、translate、degrade 等关系。gene 默认斜体，位点可用 `{sup}…{/sup}`。需要时才启用 entity_legend、连续色标或[多面板](assets/panels.json)。

以下四条命令在 Skill 根目录演示合成案例。正式绘图替换为本案规格和路径，无勘误时直接导出初稿。

```sh
python scripts/figure.py pathway assets/example.json demo/pathway.svg --record demo/evidence.json
python scripts/figure.py inspect demo/pathway.svg
python scripts/figure.py edit demo/pathway.svg assets/example-edit.json demo/revised.svg --record demo/changes.json
python scripts/figure.py export demo/revised.svg demo/revised --formats pdf,png --dpi 300
```

打开导出件，按最终尺寸检查文字、端点、色标、图例、画布和 DPI。需要字体嵌入时加 `--require-embedded-fonts`。逐条处理 warnings、conflicts 和导出错误。缺少定位、引文不符或科学冲突时可先保留草稿，回查材料后修订。无法解决时明确列出受影响对象、缺少的证据或失败的格式。

将原 case_id、全部 output_contract 字段和实际交付路径写入 `/app/output/result.json`，按原约定报告状态。可以直接编写结果，按需使用 audit、result 或 `python scripts/figure.py check-result /input/case.json /app/output/result.json`。确认每个文件都能打开，编辑后保留原证据与修订回执。依赖及排错见[运行手册](references/runtime.md)。
