"""Compile an evidence-linked apparatus or workflow grid into an editable figure spec."""

from collections import defaultdict
from graphlib import CycleError, TopologicalSorter
from itertools import combinations, pairwise
import unicodedata

from figure_model import LINK_STYLES, point, positive

SIDES = {"L": (-1, 0), "R": (1, 0), "T": (0, -1), "B": (0, 1)}
LEGENDS = {
    "en": ("Material flow", "Return flow", "Signal", "Power", "Assembly", "Step order", "Feedback"),
    "zh": ("物料流向", "回流", "信号", "供能", "装配关系", "步骤顺序", "反馈"),
}


def visual_width(value):
    def advance(char):
        if unicodedata.combining(char):
            return 0
        if unicodedata.east_asian_width(char) in "WF" or char in "MW@%":
            return 1
        if char in " .,:;'!ilI1|":
            return 0.32
        return 0.62

    return sum(map(advance, value))


def port_position(box, port):
    x, y, w, h = box
    side = port["side"]
    dx, dy = SIDES[side]
    fraction = float(port.get("fraction", 0.5))
    if not 0.1 <= fraction <= 0.9:
        raise ValueError("port fraction must be between 0.1 and 0.9")
    return (x + w * ((dx + 1) / 2 if dx else fraction),
            y + h * ((dy + 1) / 2 if dy else fraction))


def outward(port, next_point, side):
    dx, dy = SIDES[side]
    x = next_point[0] - port[0]
    y = next_point[1] - port[1]
    return (x * dy == 0 and y * dx == 0) and x * dx + y * dy > 0


def route_between(start, end, side_a, side_b, via, edge_id):
    if via is None:
        if start[0] == end[0] or start[1] == end[1]:
            via = []
        elif {side_a, side_b} == {"R", "L"}:
            mid = (start[0] + end[0]) / 2
            via = [(mid, start[1]), (mid, end[1])]
        elif {side_a, side_b} == {"T", "B"}:
            mid = (start[1] + end[1]) / 2
            via = [(start[0], mid), (end[0], mid)]
        else:
            raise ValueError(f"{edge_id}: specify orthogonal via points")
    route = [start, *map(point, via), end]
    if not outward(start, route[1], side_a) or not outward(end, route[-2], side_b):
        raise ValueError(f"{edge_id}: path must exit and enter ports from the specified sides; adjust via")
    if any((a[0] == b[0]) == (a[1] == b[1]) for a, b in pairwise(route)):
        raise ValueError(f"{edge_id}: every segment must be orthogonal and nonzero")
    return route


def through_box(a, b, box):
    x, y, w, h = box
    if a[0] == b[0]:
        return x < a[0] < x + w and min(a[1], b[1]) < y + h and max(a[1], b[1]) > y
    return y < a[1] < y + h and min(a[0], b[0]) < x + w and max(a[0], b[0]) > x


def validate_sequence(nodes, edges):
    graph = TopologicalSorter()
    for edge in edges:
        if edge.get("semantic") != "sequence":
            continue
        src, dst = edge["from"], edge["to"]
        a, b = nodes[src].get("step"), nodes[dst].get("step")
        if type(a) is int and type(b) is int and a > b:
            raise ValueError(f"{edge['id']}: sequence reverses the declared step numbers")
        graph.add(dst, src)
    try:
        list(graph.static_order())
    except CycleError as exc:
        raise ValueError(f"sequence contains a cycle {exc.args[1]}; use feedback for source-supported loops") from exc


def optional_label(labels, key, label, x, y, refs, *, size, anchor="start"):
    if label:
        labels.append(dict(id=key, label=label, x=x, y=y, refs=refs, size=size, anchor=anchor))


def compile_workflow(model):
    sources = model["sources"]

    def refs(item, locator):
        ids = item.get("refs")
        if not isinstance(ids, list) or not ids or any(key not in sources for key in ids):
            raise ValueError(f"{locator}: list at least one declared source in refs")
        return ids

    nodes = model["components"]
    if not nodes:
        raise ValueError("components must contain at least one entry")
    raw_links = model.get("connections", [])
    w, h = map(positive, model.get("node_size", [172, 68]))
    gx, gy = map(positive, model.get("gap", [92, 76]))
    margin, top, size = 48, 108, positive(model.get("text_size", 17))
    boxes, by_id, port_data, occupied = {}, {}, {}, set()
    components, edges, warnings = [], [], []
    labels = [dict(id="workflow-title", x=margin, y=65, size=31, bold=True,
                   label=model["title"], decorative=True)]
    for node in nodes:
        key = node["id"]
        col, row = node["slot"]
        if any(type(v) is not int or v < 0 or v > 60 for v in (col, row)):
            raise ValueError(f"{key}: slot must contain nonnegative integers up to 60")
        if key in by_id or (col, row) in occupied:
            raise ValueError(f"{key}: repeated component ID or occupied slot {(col, row)}")
        by_id[key] = node
        occupied.add((col, row))
        x, y = margin + col * (w + gx), top + row * (h + gy)
        boxes[key] = x, y, w, h
        label = node["label"]
        if "step" in node:
            label = f"{node['step']}. {label}"
        available = w - (61 if node.get("symbol") else 20)
        if max(map(visual_width, label.split("\n"))) * size > available:
            warnings.append(f"{key}: label may exceed its box; wrap label or increase node_size")
        ports = node.get("ports", {})
        details = {field: node[field] for field in ("step", "phase", "parameters", "ports") if field in node}
        components.append(dict(id=key, x=x, y=y, w=w, h=h, label=label, size=size,
                               symbol=node.get("symbol"), refs=refs(node, key), details=details,
                               fill=node.get("fill", "#EDF4F6"), stroke=node.get("stroke", "#5B7684")))
        coordinates = set()
        for port_id, port in ports.items():
            locator = f"{key}.{port_id}"
            coordinates_xy = port_position(boxes[key], port)
            if coordinates_xy in coordinates:
                raise ValueError(f"{locator}: duplicate port anchor on {key}")
            coordinates.add(coordinates_xy)
            port_data[key, port_id] = coordinates_xy, port["side"]
            port_refs = refs(port, locator)
            px, py = coordinates_xy
            side = port["side"]
            optional_label(labels, f"port-{key}-{port_id}", port.get("label"), px - 5 if side == "L" else px + 5 if side == "R" else px,
                           py - 7 if side != "B" else py + 15, port_refs, size=11,
                           anchor={"L": "end", "R": "start"}.get(side, "middle"))
    color_refs = defaultdict(list)
    width = max(max(left + w for left, *_ in boxes.values()) + margin,
                int(visual_width(model["title"]) * 31 + 2 * margin + 1))
    plot_bottom = max(y + h for _, y, _, _ in boxes.values())
    routes = {}
    for edge in raw_links:
        key = edge["id"]
        semantic = edge["semantic"]
        if semantic not in LINK_STYLES:
            raise ValueError(f"{key}: unknown semantic {semantic}")
        src, src_port = edge["from"]
        dst, dst_port = edge["to"]
        if (src, src_port) not in port_data or (dst, dst_port) not in port_data:
            raise ValueError(f"{key}: from and to must bind to declared component ports")
        a, side_a = port_data[src, src_port]
        b, side_b = port_data[dst, dst_port]
        route = route_between(a, b, side_a, side_b, edge.get("via"), key)
        if any(x < 14 or x > width - 14 or y < 84 for x, y in route):
            raise ValueError(f"{key}: route exceeds drawable area; use more grid space or adjust via")
        plot_bottom = max(plot_bottom, *(y for _, y in route))
        for name, bounds in boxes.items():
            if any(through_box(p, q, bounds) for p, q in pairwise(route)):
                warnings.append(f"{key}: route passes through {name}; adjust via")
        edge_refs = refs(edge, key)
        color_refs[semantic].extend(edge_refs)
        details = {field: edge[field] for field in ("condition", "parameters") if field in edge}
        details.update(from_port=src_port, to_port=dst_port)
        routes[key] = route
        item = dict(id=key, kind="association" if semantic == "assembly" else "flow", semantic=semantic,
                    refs=edge_refs, start=a, end=b, via=route[1:-1], label=edge.get("label", ""),
                    details=details, line_width=2.2, **{"from": src, "to": dst})
        if "label_at" in edge:
            item["label_at"] = edge["label_at"]
        edges.append(item)
    validate_sequence(by_id, edges)
    for (first, a), (second, b) in combinations(routes.items(), 2):
        for p, q in pairwise(a):
            for r, s in pairwise(b):
                if (p[0] == q[0]) == (r[0] == s[0]):
                    continue
                v, z, l, k = (p, q, r, s) if p[0] == q[0] else (r, s, p, q)
                if min(l[0], k[0]) < v[0] < max(l[0], k[0]) and min(v[1], z[1]) < l[1] < max(v[1], z[1]):
                    warnings.append(f"{first} / {second}: crossing without a junction at ({v[0]:g}, {l[1]:g})")
    legends = []
    legend_names = dict(zip(LINK_STYLES, LEGENDS[model.get("language", "en")], strict=True))
    legend_gap = 150
    columns = max(1, int((width - 2 * margin + 10) / legend_gap))
    for index, semantic in enumerate(color_refs):
        row, col = divmod(index, columns)
        legends.append(dict(id=f"legend-{semantic}", semantic=semantic, label=legend_names[semantic],
                            x=margin + col * legend_gap, y=plot_bottom + 52 + row * 28,
                            refs=list(dict.fromkeys(color_refs[semantic]))))
    end_y = legends[-1]["y"] + 34 if legends else plot_bottom + 40
    if caption := model.get("caption"):
        labels.append(dict(id="workflow-caption", x=margin, y=end_y, size=11, fill="#526577",
                           label=caption, decorative=True))
        end_y += 24
    spec = {k: model[k] for k in ("title", "version", "sources", "font", "width_mm", "uncertainties") if k in model}
    spec.update(view=[width, end_y], nodes=components, edges=edges, labels=labels, legends=legends)
    return spec, warnings
