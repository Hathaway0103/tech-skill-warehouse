# 可复核样例

这是三组人工构造的产率数据。置信区间由输入直接给出。以 Skill 根目录为当前目录，执行 `python -B scripts/figure.py build examples/golden/spec.json out/golden`。

打开实际图稿，抽查第 3 行的柱高 55%、区间 51–60% 和 SVG ID `yield-s1-r3`。用 `expected.json` 核对审计中的源单元格、导出设置和回读。图注应标示误差线代表原始数据中给出的 95% CI。
