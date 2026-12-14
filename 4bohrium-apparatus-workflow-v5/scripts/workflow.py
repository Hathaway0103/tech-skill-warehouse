"""Compile an evidence-linked apparatus or workflow grid into an editable figure spec."""

from collections import defaultdict
from graphlib import CycleError, TopologicalSorter
from heapq import heappop, heappush
from itertools import combinations, pairwise
from math import isqrt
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
    return through_bounds(a, b, (x, y, x + w, y + h))


def through_bounds(a, b, bounds):
    left, top, right, bottom = bounds
    if a[0] == b[0]:
        return left < a[0] < right and min(a[1], b[1]) < bottom and max(a[1], b[1]) > top
    return top < a[1] < bottom and min(a[0], b[0]) < right and max(a[0], b[0]) > left


def simplify_route(route):
    result = []
    for p in route:
        if result and p == result[-1]:
            continue
        if len(result) >= 2 and any(result[-2][i] == result[-1][i] == p[i] for i in (0, 1)):
            result[-1] = p
        else:
            result.append(p)
    return result


def auto_route(start, end, side_a, side_b, boxes, width, gap, edge_id):
    try:
        legacy = route_between(start, end, side_a, side_b, None, edge_id)
    except ValueError:
        legacy = None
    if legacy and not any(through_box(a, b, box) for a, b in pairwise(legacy) for box in boxes):
        return legacy

    # Search a visibility grid through box margins and the two outward stubs.
    clearance = min(18, gap[0] / 3, gap[1] / 3)

    def stub(p, side):
        dx, dy = SIDES[side]
        return p[0] + dx * clearance, p[1] + dy * clearance

    a, b = stub(start, side_a), stub(end, side_b)
    if a != b:
        # Exclude the interior of the inflated boxes from the search. The
        # endpoint stubs are the only segments allowed to enter these margins.
        obstacles = [(x - clearance, y - clearance, x + w + clearance, y + h + clearance)
                     for x, y, w, h in boxes]
        xs, ys = {a[0], b[0]}, {a[1], b[1]}
        for left, top, right, bottom in obstacles:
            xs.update((left, right))
            ys.update((top, bottom))
        xs = sorted(x for x in xs if 14 <= x <= width - 14)
        ys = sorted(y for y in ys if y >= 84)
        x_indices = {value: i for i, value in enumerate(xs)}
        y_indices = {value: i for i, value in enumerate(ys)}

        def neighbors(p):
            i, j = x_indices[p[0]], y_indices[p[1]]
            for axis, direction in ((0, -1), (0, 1), (1, -1), (1, 1)):
                if axis == 0 and 0 <= i + direction < len(xs):
                    yield (xs[i + direction], p[1]), axis
                if axis == 1 and 0 <= j + direction < len(ys):
                    yield (p[0], ys[j + direction]), axis

        def distance(p, q):
            return abs(p[0] - q[0]) + abs(p[1] - q[1])

        first = a, int(side_a in {"T", "B"})
        last = b, int(side_b in {"T", "B"})
        queue = [(distance(a, b), 0, first)]
        costs = {first: 0}
        parent = {}
        best = None
        while queue:
            estimate, cost, state = heappop(queue)
            if best and estimate >= best[0]:
                break
            if cost != costs[state]:
                continue
            p, axis = state
            if p == b:
                total = cost + 24 * (state != last)
                if best is None or total < best[0]:
                    best = total, state
                continue
            for q, next_axis in neighbors(p):
                candidate = cost + distance(p, q) + 24 * (axis != next_axis)
                target = q, next_axis
                if candidate >= costs.get(target, float("inf")):
                    continue
                if any(through_bounds(p, q, obstacle) for obstacle in obstacles):
                    continue
                costs[target] = candidate
                parent[target] = state
                heappush(queue, (candidate + distance(q, b), candidate, target))
        if best is None:
            raise ValueError(f"{edge_id}: no clear orthogonal route; increase grid space or specify via")
        points = []
        _, state = best
        while state != first:
            points.append(state[0])
            state = parent[state]
        route = simplify_route([start, a, *reversed(points), end])
    else:
        route = simplify_route([start, a, end])
    return route_between(start, end, side_a, side_b, route[1:-1], edge_id)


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


def layout_slots(nodes, edges, slots):
    remaining = nodes.keys() - slots.keys()
    if not remaining:
        return slots
    successors = {key: set() for key in nodes}
    for edge in edges:
        if edge["semantic"] == "sequence":
            successors[edge["from"]].add(edge["to"])

    # A material loop is a valid topology. Keep its edges in the drawing,
    # using only the acyclic part to choose columns.
    for edge in edges:
        if edge["semantic"] != "material":
            continue
        src, dst = edge["from"], edge["to"]
        pending, seen = [dst], set()
        while pending:
            node = pending.pop()
            if node == src:
                break
            if node not in seen:
                seen.add(node)
                pending.extend(successors[node])
        else:
            successors[src].add(dst)

    used = set(slots.values())
    if any(successors.values()):
        order = TopologicalSorter({key: [] for key in nodes})
        backbone = set()
        for src, targets in successors.items():
            for dst in sorted(targets):
                order.add(dst, src)
                backbone.update((src, dst))
        rank = dict.fromkeys(nodes, 0)
        for key in order.static_order():
            if key in slots:
                rank[key] = slots[key][0]
            for dst in successors[key]:
                rank[dst] = max(rank[dst], rank[key] + 1)

        def place(key, col, start_row=0):
            rows = (*range(start_row, 61), *range(start_row))
            row = next((row for row in rows if (col, row) not in used), None)
            if col > 60 or row is None:
                raise ValueError(f"{key}: automatic slot exceeds grid; specify slots")
            slots[key] = col, row
            used.add((col, row))

        for key in nodes:
            if key in remaining and key in backbone:
                place(key, rank[key])
        # Keep instruments and their readout near the connected equipment.
        pending = {key: [] for key in nodes if key not in slots}
        for edge in edges:
            src, dst, semantic = edge["from"], edge["to"], edge["semantic"]
            if semantic in {"assembly", "signal", "power"}:
                if src in pending:
                    pending[src].append((dst, semantic, -1))
                if dst in pending:
                    pending[dst].append((src, semantic, 1))
        while pending:
            placed = []
            for key, neighbors in pending.items():
                attached = next(((slots[peer], kind, direction) for peer, kind, direction in neighbors
                                 if peer in slots), None)
                if attached:
                    (col, row), kind, direction = attached
                    if kind == "assembly":
                        place(key, col, row + 1)
                    else:
                        place(key, min(60, max(0, col + direction)), row)
                    placed.append(key)
            if not placed:
                for key in pending:
                    place(key, 0)
                break
            for key in placed:
                del pending[key]
    else:
        columns = min(61, max(isqrt(len(nodes) - 1) + 1, max((col + 1 for col, _ in used), default=1)))
        free = ((col, row) for row in range(61) for col in range(columns) if (col, row) not in used)
        for key in nodes:
            if key in remaining:
                slot = next(free, None)
                if slot is None:
                    raise ValueError(f"{key}: automatic slot exceeds grid; specify slots")
                slots[key] = slot
    return slots


def endpoint(value, nodes, key):
    if isinstance(value, str):
        node, port = value, None
    elif isinstance(value, (list, tuple)) and len(value) == 2 and all(isinstance(v, str) for v in value):
        node, port = value
    else:
        raise ValueError(f"{key}: endpoint must be a component ID or [component ID, port ID]")
    if node not in nodes:
        raise ValueError(f"{key}: unknown component {node!r}")
    if port is not None and port not in nodes[node].get("ports", {}):
        raise ValueError(f"{key}: from and to must bind to declared component ports")
    return node, port


def drawing_anchors(edges, slots, boxes, port_data):
    groups = defaultdict(list)
    for edge in edges:
        src, dst = edge["from"], edge["to"]
        sides = ("R", "L")
        if edge["semantic"] in {"return", "feedback"} and slots[src][0] >= slots[dst][0]:
            sides = ("T", "T") if src != dst else ("T", "L")
        elif (edge["semantic"] in {"assembly", "signal", "power"}
              and slots[src][0] == slots[dst][0] and slots[src][1] != slots[dst][1]):
            sides = ("B", "T") if slots[src][1] < slots[dst][1] else ("T", "B")
        for role, node, peer, side in zip(("from", "to"), (src, dst), (dst, src), sides):
            if edge[f"{role}_port"] is None:
                col, row = slots[peer]
                peer_order = (row, col) if side in {"L", "R"} else (col, row)
                groups[node, side].append((peer_order, edge["id"], role))

    used = defaultdict(set)
    for (node, _), (position, _) in port_data.items():
        used[node].add(position)
    anchors = {}
    for (node, side), group in groups.items():
        for index, (_, key, role) in enumerate(sorted(group), start=1):
            fraction = 0.1 + 0.8 * index / (len(group) + 1)
            position = port_position(boxes[node], {"side": side, "fraction": fraction})
            if position in used[node]:
                for index in range(1, len(used[node]) + 2):
                    fraction = 0.1 + 0.8 * index / (len(used[node]) + 2)
                    position = port_position(boxes[node], {"side": side, "fraction": fraction})
                    if position not in used[node]:
                        break
                else:
                    raise ValueError(f"{key}: no distinct drawing anchor on {node}; increase node_size")
            used[node].add(position)
            anchors[key, role] = position, side
    return anchors


def optional_label(labels, key, label, x, y, refs, *, size, anchor="start"):
    if label:
        labels.append(dict(id=key, label=label, x=x, y=y, refs=refs, size=size, anchor=anchor))


def compile_workflow(model):
    if "operations" in model or "source_svg" in model:
        raise ValueError("original SVG edits require edit or fullcase with source_svg")
    if model.get("nodes") or model.get("edges") or model.get("legends"):
        raise ValueError("use workflow --figure-spec first, then add nodes/edges/legends to the expanded build spec")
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
    boxes, by_id, port_data, slots, occupied = {}, {}, {}, {}, set()
    components, edges, warnings = [], [], []
    labels = [dict(id="workflow-title", x=margin, y=65, size=31, bold=True,
                   label=model["title"], decorative=True)]
    for node in nodes:
        key = node["id"]
        if key in by_id:
            raise ValueError(f"{key}: repeated component ID")
        by_id[key] = node
        if "slot" in node:
            slot = node["slot"]
            if (not isinstance(slot, (list, tuple)) or len(slot) != 2
                    or any(type(v) is not int or v < 0 or v > 60 for v in slot)):
                raise ValueError(f"{key}: slot must contain nonnegative integers up to 60")
            if tuple(slot) in occupied:
                raise ValueError(f"{key}: occupied slot {tuple(slot)}")
            occupied.add(tuple(slot))
            slots[key] = tuple(slot)
    links = []
    link_ids = set()
    for edge in raw_links:
        key = edge["id"]
        if key in link_ids:
            raise ValueError(f"{key}: repeated connection ID")
        link_ids.add(key)
        if edge["semantic"] not in LINK_STYLES:
            raise ValueError(f"{key}: unknown semantic {edge['semantic']}")
        src, src_port = endpoint(edge["from"], by_id, key)
        dst, dst_port = endpoint(edge["to"], by_id, key)
        links.append({**edge, "from": src, "to": dst, "from_port": src_port, "to_port": dst_port})
    validate_sequence(by_id, links)
    layout_slots(by_id, links, slots)
    for key, node in by_id.items():
        col, row = slots[key]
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
    anchors = drawing_anchors(links, slots, boxes, port_data)
    routes = {}
    for edge in links:
        key = edge["id"]
        semantic = edge["semantic"]
        src, dst = edge["from"], edge["to"]
        src_port, dst_port = edge["from_port"], edge["to_port"]
        a, side_a = port_data[src, src_port] if src_port is not None else anchors[key, "from"]
        b, side_b = port_data[dst, dst_port] if dst_port is not None else anchors[key, "to"]
        via = edge.get("via")
        if via is None:
            route = auto_route(a, b, side_a, side_b, boxes.values(), width, (gx, gy), key)
        else:
            route = route_between(a, b, side_a, side_b, via, key)
        if any(x < 14 or x > width - 14 or y < 84 for x, y in route):
            raise ValueError(f"{key}: route exceeds drawable area; use more grid space or adjust via")
        plot_bottom = max(plot_bottom, *(y for _, y in route))
        for name, bounds in boxes.items():
            if any(through_box(p, q, bounds) for p, q in pairwise(route)):
                warnings.append(f"{key}: route passes through {name}; adjust via")
        edge_refs = refs(edge, key)
        color_refs[semantic].extend(edge_refs)
        details = {field: edge[field] for field in ("condition", "parameters") if field in edge}
        for field in ("from_port", "to_port"):
            if edge[field] is not None:
                details[field] = edge[field]
        routes[key] = route
        item = dict(id=key, kind="association" if semantic == "assembly" else "flow", semantic=semantic,
                    refs=edge_refs, start=a, end=b, via=route[1:-1], label=edge.get("label", ""),
                    details=details, line_width=2.2, **{"from": src, "to": dst})
        if "label_at" in edge:
            item["label_at"] = edge["label_at"]
        edges.append(item)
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
    # Keep the computed port geometry and legend when adding a detail or data panel.
    if "view" in model:
        vw, vh = map(positive, model["view"])
        if vw < width or vh < end_y:
            raise ValueError(f"view would crop the workflow; use at least [{width:g}, {end_y:g}]")
        spec["view"] = [vw, vh]
    for field in ("geometry", "regions", "charts", "height_mm", "background"):
        if field in model:
            spec[field] = model[field]
    labels.extend(model.get("labels", []))
    return spec, warnings
