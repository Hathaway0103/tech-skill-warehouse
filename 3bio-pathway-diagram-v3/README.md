# 生物机制与通路图绘制 v3

从论文、图注与源表生成分层 SVG，或按对象 ID 修订现有 SVG。调用者负责核实材料，脚本记录来源、数据映射、变更和导出结果。

## 本地试用

在本目录使用 Python 3.11+。基础绘图仅用标准库。导出可安装 PyMuPDF，复杂契约校验可安装 jsonschema 4.18+。

```sh
python scripts/selftest.py
python scripts/figure.py pathway assets/panels.json demo/panels.svg --record demo/evidence.json
python scripts/figure.py audit demo/evidence.json demo/audit.json
python scripts/figure.py export demo/panels.svg demo/panels --formats pdf,png --dpi 300
```

教学示例使用合成数据。打开图稿后可从 pa-A 查到节点、颜色和原始表行。假说反馈为虚线。Signal L 缺少分子类型的提示是有意保留的示例。没有渲染器时仍可生成 SVG 与证据记录。

## 按任务选入口

- [Skill 入口](SKILL.md)说明运行路径、勘误和交付流程。
- [证据提取](references/extraction.md)说明如何从材料建立主张和定位。
- [通路规格](references/pathway.md)说明节点、关系、布局、色标和面板。
- [图稿规格](references/figure-model.md)说明图表、误差、比较与自定义几何。
- [运行手册](references/runtime.md)说明可选依赖、交付草稿与故障处理。
