# 判图型速查

快速通道第 3 步用得上。三问定命令，不要凭"看起来像流程图"就选 `workflow`。

## 三问

1. **有没有激活/抑制/可逆关系？** 有 → `build`。
   `workflow` 的语义只有七种：material、return、signal、power、assembly、sequence、feedback。它们描述"东西怎么流、事怎么排"，描述不了"谁促进谁、谁压制谁"。
2. **有没有区室/包含（膜上、胞质、细胞器、局部放大框）？** 有 → `build`。
   `workflow` 没有 `regions`。`build` 的 `regions` 加节点 `parent` 才能表达"这个蛋白在膜上、那个在胞质"。
3. **有没有真实数值要画？** 有 → `build` + `charts`。
   `workflow` 不读 CSV。

三问全否 → `workflow`（装置、管路、工序、阶段路线）。

## 命令与字段对照

| 需求 | `workflow` | `build` |
| --- | --- | --- |
| 关系类型字段 | `connections[].semantic` | `edges[].kind` |
| 可用取值 | material / return / signal / power / assembly / sequence / feedback | activate / inhibit / reversible / inferred / association / flow |
| 方框/节点 | `components[]` + `slot`（自动排布） | `nodes[]` + `x/y/w/h`（手动坐标） |
| 区室 | 无 | `regions[]`，节点写 `parent` |
| 定量图 | 无 | `charts[]` + CSV |
| 端口 | `ports` + `from:[id,port]` | 无端口，用 `via` 或 `start/end` |
| 自动布线 | 是 | 是，可加 `via` 显式折点 |

## 箭头长什么样

| kind | 端点 |
| --- | --- |
| `activate` / `flow` | 实心箭头 |
| `inhibit` | T 形横杠 |
| `reversible` | 两端开口 |
| `inferred` | 开口 + 虚线 |
| `association` | 无端点 |

画出来不对，就是 kind 写错了。

## 常见误判

- **"信号通路"看着像流程 → 用 workflow。** 错。通路的核心信息是激活与抑制，`workflow` 画不出 T 形端，正确性直接丢。
- **"技术路线图"里有并行 → 以为要 build。** 不必。`workflow` 的 sequence + feedback 已能表达并行分支与回退，且自带自动布线。
- **混排案例只画了装置部分。** 一张图里既有装置又有数据图时，用 `build` 一次画完（regions + nodes + charts 共存），不要拆成两张各交一半。
- **材料只给了通路名没给关系。** 关系写进 `uncertainties`，主图只放有证据支持的边。宁可少一条边，不要编一条边。

## 最小骨架

`build` 的最小可用规格（坐标单位是 viewBox 用户单位，`width_mm` 决定物理尺寸）：

```json
{
  "title": "Example", "version": "1", "view": [900, 420], "width_mm": 180,
  "sources": {"s1": {"file": "source.txt", "locator": "line 3"}},
  "regions": [{"id": "cytosol", "label": "Cytosol", "x": 40, "y": 180, "w": 820, "h": 160, "refs": ["s1"]}],
  "nodes": [
    {"id": "a", "label": "A", "parent": "cytosol", "x": 60, "y": 230, "w": 140, "h": 50, "refs": ["s1"]},
    {"id": "b", "label": "B", "parent": "cytosol", "x": 320, "y": 230, "w": 140, "h": 50, "refs": ["s1"]}
  ],
  "edges": [{"id": "a-b", "from": "a", "to": "b", "kind": "inhibit", "label": "suppresses", "refs": ["s1"]}]
}
```

要点：`view` 与 `width_mm` 的宽高比必须一致（容差 0.5%），否则渲染直接报错；`parent` 指向的区室必须完整包住该节点的框。
