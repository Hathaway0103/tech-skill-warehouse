"""Deterministic placement and rectilinear routing for a newly drawn pathway."""

from collections import defaultdict
from heapq import heappop, heappush
from itertools import product
from statistics import median
from math import ceil, sqrt
from unicodedata import east_asian_width

from figure_model import box, center, number, plain, point, positive


def extent(label, size):
    lines = plain(label).splitlines() or [""]
    units = max(sum(1 if east_asian_width(c) in "WF" else 0.62 for c in line) for line in lines)
    return ceil(units * size), ceil(1.3 * size * len(lines))


def overlap(a, b, pad=0):
    x, y, w, h = a
    u, v, s, t = b
    return x < u + s + pad and u < x + w + pad and y < v + t + pad and v < y + h + pad


def rank_nodes(nodes, edges):
    graph = {key: [] for key in nodes}
    for e in edges:
        if e["relation"] not in {"bind", "associate", "reversible"}:
            graph[e["from"]].append((e["to"], e["id"]))
    active, done, backwards, order = set(), set(), set(), []

    def visit(key):
        active.add(key)
        for target, eid in graph[key]:
            if target in active:
                backwards.add(eid)
            elif target not in done:
                visit(target)
        active.remove(key)
        done.add(key)
        order.append(key)

    for key in nodes:
        if key not in done:
            visit(key)
    ranks = dict.fromkeys(nodes, 0)
    for key in reversed(order):
        for target, eid in graph[key]:
            if eid not in backwards:
                ranks[target] = max(ranks[target], ranks[key] + 1)
    return ranks, backwards


def wrap_outlier(node, typical):
    label = node["label"]
    width, _ = extent(label, node.get("size", 17))
    if width <= 1.8 * typical or "\n" in label or "{" in label or "x" in node or "w" in node:
        return
    breaks = [i for i, c in enumerate(label) if c.isspace() or east_asian_width(c) in "WF"]
    if breaks:
        cut = min(breaks, key=lambda i: abs(i - len(label) / 2))
        if cut:
            node["display_label"] = label[:cut].rstrip() + "\n" + label[cut:].lstrip()


def place(spec, usable_w, relations):
    nodes = {n["id"]: n for n in spec["nodes"]}
    regions = {r["id"]: r for r in spec.get("regions", [])}
    ranks, feedback = rank_nodes(nodes, spec["edges"])
    bands, fixed, membrane = defaultdict(list), {}, set()
    typical = median([extent(n["label"], n.get("size", 17))[0] for n in nodes.values()] or [100])
    for key, n in nodes.items():
        if ("x" in n) != ("y" in n):
            raise ValueError(f"{key}: provide both x and y to pin a node")
        wrap_outlier(n, typical)
        tw, th = extent(n.get("display_label", n["label"]), positive(n.get("size", 17)))
        factor = {"diamond": 1.65, "hexagon": 1.22, "ellipse": 1.12}.get(n.get("shape"), 1)
        n.setdefault("w", max(64, ceil(tw * factor) + 22))
        n.setdefault("h", max(38, ceil(th * factor) + 16))
        if "x" in n:
            fixed[key] = box(n)
        band = n.get("membrane", n.get("parent"))
        if band is not None and band not in regions:
            raise ValueError(f"{key}: unknown region {band}")
        if "membrane" in n:
            membrane.add(band)
        bands[band].append(n)
    gaps = {}
    for e in spec["edges"]:
        w, _ = extent(e.get("label") or relations[e["relation"]][1], e.get("size", 13))
        gaps[e["from"], e["to"]] = max(58, w + 14, 12 * positive(e.get("line_width", 2)) + 20)

    def gap(left, right):
        return max((gaps.get((a["id"], b["id"]), 62) for a in left for b in right), default=62)

    # Keep ranks in order and budget only the actual widths of adjacent columns.
    occupied = list(fixed.values())
    y, right, columns, reverse = 42, 0, 1, False
    auto_bands = []
    for band in [*regions, None]:
        members = bands[band]
        if not members and band is None:
            continue
        r = regions.get(band, {})
        pinned = all(k in r for k in ("x", "y", "w", "h"))
        if not pinned and any(k in r for k in ("x", "y", "w", "h")):
            raise ValueError(f"{band}: give a complete region box or omit its geometry")
        if r.get("parent") and not pinned:
            raise ValueError(f"{band}: nested regions need explicit region boxes")
        bx, by, bw, bh = box(r) if pinned else (26, y, usable_w - 52, 0)
        head = extent(r.get("label", ""), r.get("size", 14))[0] + 30
        thin = band in membrane
        pad = max(28, head) if thin else 26
        limit = bw - pad - 26
        levels = defaultdict(list)
        for n in members:
            levels[ranks[n["id"]]].append(n)
        groups = [[n] for n in members] if thin else [levels[k] for k in sorted(levels)]
        rows, widths, width = [[]], [], 0
        for column in groups:
            cw = max(positive(n["w"]) for n in column)
            space = gap(rows[-1][-1][0], column) if rows[-1] else 0
            if rows[-1] and width + space + cw > limit and not thin:
                widths.append(width)
                rows.append([])
                width = space = 0
            rows[-1].append((column, width + space + cw / 2))
            width += space + cw
        widths.append(width)
        span = max(widths)
        if not pinned:
            bw = max(230, head + 28, span + pad + 26)
        top = by + (54 if band is not None else 12)
        for row, width in zip(rows, widths):
            columns = max(columns, len(row))
            heights = [
                max(positive(col[j]["h"]) for col, _ in row if j < len(col))
                for j in range(max((len(col) for col, _ in row), default=0))
            ]
            row_bottom = top
            for col, offset in row:
                cx = bx + pad + (span - offset if reverse else offset)
                cy = top
                for n, h in zip(col, heights):
                    if n["id"] not in fixed:
                        x = cx - n["w"] / 2
                        ny = (by + (bh if pinned else 22) / 2 if thin else cy + h / 2) - n["h"] / 2
                        while not thin and any(
                            overlap((x, ny, n["w"], n["h"]), prev, 18) for prev in occupied
                        ):
                            ny += h + 54
                        n.update(x=x, y=ny)
                        occupied.append(box(n))
                    cy = n["y"] + n["h"] + 68
                    row_bottom = max(row_bottom, cy)
            top = row_bottom
            if len(row) > 1:
                reverse = not reverse
        if not pinned:
            bw = max([bw, *(n["x"] + n["w"] - bx + 26 for n in members)])
            bh = 22 if thin else max([60, *(n["y"] + n["h"] - by + 48 for n in members)])
            if band is not None:
                r.update(x=bx, y=by, w=bw, h=bh)
                auto_bands.append(r)
        right = max(right, bx + bw)
        y = max(y, by + bh + (54 if thin else 38))
    for r in auto_bands:
        # Align the short rows across bands, including a single transmembrane receptor.
        shift = (right - r["x"] - r["w"]) / 2
        if not fixed:
            for n in bands[r["id"]]:
                n["x"] += shift
        r["w"] = right - r["x"]
    return nodes, feedback, fixed, right, y, columns


def clear(a, b, boxes):
    x, y = a
    u, v = b
    if x == u:
        return all(not (l < x < l + w and min(y, v) < t + h and max(y, v) > t) for l, t, w, h in boxes)
    if y == v:
        return all(not (t < y < t + h and min(x, u) < l + w and max(x, u) > l) for l, t, w, h in boxes)
    return False


def orthogonal(start, end, boxes, used, borders):
    def allowed(p, q):
        if not clear(p, q, boxes):
            return False
        x, y = p
        u, v = q
        for l, t, w, h in borders:
            if y == v and min(abs(y - t), abs(y - t - h)) < 10 and min(x, u) < l + w and max(x, u) > l:
                return False
            if x == u and min(abs(x - l), abs(x - l - w)) < 10 and min(y, v) < t + h and max(y, v) > t:
                return False
        return True

    # Prefer a clear line, elbow or dogleg before expanding any search grid.
    x, y = start
    u, v = end
    midway = (y + v) / 2
    if any(a[1] == b[1] == midway for a, b in used):
        midway += 16
    for path in (
        [start, end],
        [start, (x, midway), (u, midway), end],
        [start, (x, v), end],
        [start, (u, y), end],
        [start, ((x + u) / 2, y), ((x + u) / 2, v), end],
    ):
        if all(allowed(p, q) for p, q in zip(path, path[1:])):
            return compact(path)
    if any(not clear(p, p, boxes) for p in (start, end)):
        raise ValueError("blocked port")
    # Sparse obstacle grid, with an admissible Manhattan distance heuristic.
    xs = sorted({start[0], end[0], *(v for x, y, w, h in boxes for v in (x, x + w))})
    ys = sorted({start[1], end[1], *(v for x, y, w, h in boxes for v in (y, y + h))})
    ix, iy = {v: i for i, v in enumerate(xs)}, {v: i for i, v in enumerate(ys)}
    first = (start, -1)
    q = [(0, 0, first)]
    best, prev = {first: 0}, {}
    while q:
        _, cost, state = heappop(q)
        if cost != best[state]:
            continue
        (x, y), axis = state
        if (x, y) == end:
            path = []
            while state != first:
                path.append(state[0])
                state = prev[state]
            return [start, *reversed(path)]
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            i, j = ix[x] + dx, iy[y] + dy
            if not (0 <= i < len(xs) and 0 <= j < len(ys)):
                continue
            pos = xs[i], ys[j]
            if not allowed((x, y), pos):
                continue
            direction = int(dx == 0)
            length = abs(x - pos[0]) + abs(y - pos[1])
            weight = length + (20 if axis not in {-1, direction} else 0)
            for a, b in used:
                if x == pos[0] == a[0] == b[0]:
                    weight += 2 * max(
                        0, min(max(y, pos[1]), max(a[1], b[1])) - max(min(y, pos[1]), min(a[1], b[1]))
                    )
                if y == pos[1] == a[1] == b[1]:
                    weight += 2 * max(
                        0, min(max(x, pos[0]), max(a[0], b[0])) - max(min(x, pos[0]), min(a[0], b[0]))
                    )
            nxt = pos, direction
            if cost + weight < best.get(nxt, float("inf")):
                best[nxt], prev[nxt] = cost + weight, state
                distance = abs(end[0] - pos[0]) + abs(end[1] - pos[1])
                heappush(q, (cost + weight + distance, cost + weight, nxt))
    raise ValueError("no clear edge route; space the pinned objects farther apart")


def ports(n):
    x, y, w, h = box(n)
    cx, cy = center((x, y, w, h))
    return [(cx, y), (x + w, cy), (cx, y + h), (x, cy)]


def available_port(node, side, uses):
    # A second edge on the same face receives a separate physical port.
    x, y, w, h = box(node)
    cx, cy = center((x, y, w, h))
    if uses == 0:
        return ports(node)[side]
    level = (uses + 1) // 2
    fraction = (1 if uses % 2 else -1) * (1 - 0.5**level) * 0.82
    shape = node.get("shape")
    scale = sqrt(1 - fraction * fraction) if shape == "ellipse" else 1
    if shape == "diamond":
        scale = 1 - abs(fraction)
    elif shape == "hexagon":
        scale = min(1, (1 - abs(fraction)) / 0.32) if side in (0, 2) else 1 - 0.32 * abs(fraction)
    if side in (0, 2):
        return cx + fraction * w / 2, cy + (-1 if side == 0 else 1) * h / 2 * scale
    return cx + (1 if side == 1 else -1) * w / 2 * scale, cy + fraction * h / 2


def compact(points):
    result = []
    for p in points:
        if result and p == result[-1]:
            continue
        if len(result) >= 2:
            a, b = result[-2:]
            if (
                a[0] == b[0] == p[0]
                and (b[1] - a[1]) * (p[1] - b[1]) >= 0
                or a[1] == b[1] == p[1]
                and (b[0] - a[0]) * (p[0] - b[0]) >= 0
            ):
                result.pop()
        result.append(p)
    return result


def budget_units(spec, size):
    """Layout units wide enough that a `size`-unit label renders at target_pt on width_mm."""
    width_mm = positive(spec.get("width_mm", 180))
    target_pt = positive(spec.get("target_pt", 8.0))
    return width_mm / (target_pt / 72 * 25.4 / size)


def auto_layout(spec, relations):
    # A requested minimum view can be wider than the normal 8 pt budget.
    # Adapt only default sizes before measuring nodes and routing connectors.
    if spec.get("view"):
        units = ceil(positive(spec["view"][0]) / budget_units(spec, 1))
        for group, default in (("nodes", 17), ("edges", 13), ("regions", 14)):
            for item in spec.get(group, []):
                if "x" not in item:
                    item.setdefault("size", max(default, units))
    suffix = spec.get("legend", {}).get("proposed_suffix", "(proposed)")
    verbs = [
        (e.get("label") or relations[e["relation"]][1])
        + (" " + suffix if e.get("certainty") == "proposed" else "")
        for e in spec["edges"]
    ]
    legend_width = max((extent(v, 15)[0] for v in verbs), default=0)
    size = min((positive(n.get("size", 17)) for n in spec["nodes"]), default=17)
    # 预算按“最小的正文字号”算，否则节点 17 排进 5 列、边标签 13 只剩 5.7pt。
    body = min([size, *(positive(e.get("size", 13)) for e in spec["edges"])])
    view = spec.get("view")
    budget = budget_units(spec, body)
    usable = max(360, budget)
    nodes, feedback, fixed, right, bottom, columns = place(spec, usable, relations)
    boxes = [box(n) for n in nodes.values()]
    borders = [box(r) for r in spec.get("regions", [])]
    labels = []
    for r in spec.get("regions", []):
        w, h = extent(r.get("label", ""), r.get("size", 14))
        labels.append((r["x"] + 9, r["y"] + 2, w + 6, h + 5))
    used, routes, warnings = [], {}, []
    port_use = defaultdict(int)

    def priority(e):
        a, b = (nodes[e[k]] for k in ("from", "to"))
        ax, ay = center(box(a))
        bx, by = center(box(b))
        return (e["id"] in feedback, ay != by, abs(ax - bx) + abs(ay - by))

    for e in sorted(spec["edges"], key=priority):
        a, b = nodes[e["from"]], nodes[e["to"]]
        if any(k in e for k in ("via", "start", "end")):
            routes[e["id"]] = {"origin": "explicit"}
            continue
        ax, ay = center(box(a))
        bx, by = center(box(b))
        dx, dy = bx - ax, by - ay
        cross = a.get("membrane", a.get("parent")) != b.get("membrane", b.get("parent"))
        if a is b:
            sides = (1, 0)
        elif e["id"] in feedback and not cross:
            sides = (0, 0)
        elif e["id"] in feedback and abs(dy) > 250:
            sides = (1, 1) if ax + bx >= right else (3, 3)
        elif cross:
            sides = (2, 0) if dy >= 0 else (0, 2)
        elif abs(dx) >= abs(dy):
            sides = (1, 3) if dx >= 0 else (3, 1)
        else:
            sides = (2, 0) if dy >= 0 else (0, 2)
        # Prefer distinct endpoints; shared shafts make an association look directed.
        pairs = [(i, j) for i in range(4) for j in range(4) if a is not b or i != j]

        def preference(pair):
            i, j = pair
            occupied = port_use[a["id"], i] + port_use[b["id"], j]
            distance = sum(abs(v - w) for v, w in zip(ports(a)[i], ports(b)[j]))
            return (occupied, (i != sides[0]) + (j != sides[1]), distance, pair)

        vectors = [(0, -1), (1, 0), (0, 1), (-1, 0)]
        margin = max(18, 6 * positive(e.get("line_width", 2)) + 8)

        def offset(p, side, amount):
            u, v = vectors[side]
            return p[0] + amount * u, p[1] + amount * v

        # Leave space for arrowheads and T bars when a long link passes another node.
        obstacles = [(x - 8, y - 8, w + 16, h + 16) for x, y, w, h in boxes] + labels
        spacious = [(x - 16, y - 16, w + 32, h + 32) for x, y, w, h in boxes] + labels
        lanes = [
            (min(u[0], v[0]) - 5, min(u[1], v[1]) - 5, abs(u[0] - v[0]) + 10, abs(u[1] - v[1]) + 10)
            for u, v in used
        ]
        ranked_pairs = sorted(pairs, key=preference)
        for (i, j), mode in product(ranked_pairs, ("clear", "cross", "tight")):
            protect_lanes = mode == "clear"
            start = available_port(a, i, port_use[a["id"], i])
            end = available_port(b, j, port_use[b["id"], j])
            if e["relation"] == "inhibit":
                end = offset(end, j, 4)
            p, q = offset(start, i, margin), offset(end, j, margin)
            if i == j and i in (1, 3) and cross:
                # Reserve a vertical lane outside the bands for returning arrows.
                lane = right + 16 if i == 1 else 10
                p, q = (lane, p[1]), (lane, q[1])
            if i == j and i in (0, 2):
                line = min(p[1], q[1]) if i == 0 else max(p[1], q[1])
                p, q = (p[0], line), (q[0], line)
            if min(*p, *q) < 2:
                continue
            if not clear(start, p, [box(n) for n in nodes.values() if n is not a] + labels):
                continue
            if not clear(end, q, [box(n) for n in nodes.values() if n is not b] + labels):
                continue
            if protect_lanes and not (clear(start, p, lanes) and clear(end, q, lanes)):
                continue
            try:
                bounds = spacious + lanes if protect_lanes else (spacious if mode == "cross" else obstacles)
                middle = orthogonal(p, q, bounds, used, borders)
            except ValueError:
                continue
            path = compact([start, *middle, end])
            if any(
                (b1 - a1) * (c1 - b1) + (b2 - a2) * (c2 - b2) < 0
                for (a1, a2), (b1, b2), (c1, c2) in zip(path, path[1:], path[2:])
            ):
                continue
            distance = sum(abs(x - u) + abs(y - v) for (x, y), (u, v) in zip(path, path[1:]))
            if protect_lanes and used and distance > abs(dx) + abs(dy) + 100:
                continue
            port_use[a["id"], i] += 1
            port_use[b["id"], j] += 1
            break
        else:
            raise ValueError(f"{e['id']}: no clear route; adjust pinned geometry or provide via")
        if used and not protect_lanes:
            for u, v in zip(path, path[1:]):
                if any(
                    u[d] == v[d] == m[d] == n[d]
                    and max(min(u[1 - d], v[1 - d]), min(m[1 - d], n[1 - d]))
                    < min(max(u[1 - d], v[1 - d]), max(m[1 - d], n[1 - d]))
                    for d in (0, 1)
                    for m, n in used
                ):
                    warnings.append(f"{e['id']}: a routing lane is shared, inspect or set via")
                    break
        e.update(start=start, end=end, via=path[1:-1])
        used.extend(zip(path, path[1:]))
        routes[e["id"]] = {"origin": "auto-layout", "points": path, "feedback": e["id"] in feedback}
        if "label_at" in e:
            routes[e["id"]]["label_at"] = e["label_at"]
            continue
        verb = e.get("label") or relations[e["relation"]][1]
        size = positive(e.get("size", 13))
        tw, th = extent(verb, size)
        segments = list(zip(path, path[1:]))
        options = []
        for u, v in segments:
            length = abs(v[0] - u[0]) + abs(v[1] - u[1])
            for step in (0, 1, -1, 2, -2, 3, -3, 4, -4):
                t = 0.5 + step / 10
                cx, cy = u[0] + t * (v[0] - u[0]), u[1] + t * (v[1] - u[1])
                if u[1] == v[1]:
                    positions = [(cx, cy - th / 2 - 6, False), (cx, cy + th / 2 + 6, False)]
                else:
                    positions = [(cx + tw / 2 + 3, cy, False), (cx - tw / 2 - 3, cy, False)]
                    if length * t > th / 2 + (6 if u == path[0] else 3) and length * (1 - t) > th / 2 + (
                        20 if v == path[-1] else 3
                    ):
                        positions.append((cx, cy, True))
                for x, y, inline in positions:
                    dist = abs(x - cx) + abs(y - cy)
                    if dist > 40:
                        continue
                    rect = x - tw / 2, y - th / 2, tw, th
                    if min(rect[:2]) < 5 or rect[0] + tw > max(right + 16, usable - 10):
                        continue
                    collisions = sum(overlap(rect, o, 3) for o in boxes + labels)
                    collisions += sum(
                        not clear(m, n, [rect]) for m, n in used if not (inline and (m, n) == (u, v))
                    )
                    near_border = any(
                        (
                            min(abs(y - k) for k in (by, by + bh)) < th / 2 + 2
                            and x + tw / 2 > bx
                            and x - tw / 2 < bx + bw
                        )
                        or (
                            min(abs(x - k) for k in (bx, bx + bw)) < tw / 2 + 2
                            and y + th / 2 > by
                            and y - th / 2 < by + bh
                        )
                        for bx, by, bw, bh in borders
                    )
                    cost = (collisions, near_border, 50 if inline else dist, abs(step), -length)
                    options.append((cost, rect, x, y, inline))
        if not options:
            # Never discard the whole drawing because a label needs manual placement.
            u, v = max(
                segments, key=lambda pair: abs(pair[1][0] - pair[0][0]) + abs(pair[1][1] - pair[0][1])
            )
            x = max(tw / 2 + 8, (u[0] + v[0]) / 2 + (tw / 2 + 5 if u[0] == v[0] else 0))
            y = max(th / 2 + 8, (u[1] + v[1]) / 2 - (th / 2 + 5 if u[1] == v[1] else 0))
            options.append(((1, False, 0, 0, 0), (x - tw / 2, y - th / 2, tw, th), x, y, False))
        cost, rect, x, y, inline = min(options, key=lambda opt: opt[0])
        if cost[0] or cost[1]:
            warnings.append(f"{e['id']}: label near other geometry, review or specify label_at")
        if inline:
            e["label_mask"] = rect
        e["label_at"] = x, y + size * 0.34
        labels.append(rect)
        routes[e["id"]].update(label_at=e["label_at"], label_bounds=rect)
    legend = spec.setdefault("legend", {})
    for item in spec.get("labels", []):
        x, y = number(item["x"]), number(item["y"])
        w, h = extent(item["label"], item.get("size", 16))
        left = x - {"middle": w / 2, "end": w}.get(item.get("anchor"), 0)
        if left < 0 or y - item.get("size", 16) < 0:
            warnings.append(f"{item['id']}: move annotation away from left or upper canvas boundary")
        right, bottom = max(right, left + w), max(bottom, y + h)
    right = max([right, *(p[0] for segment in used for p in segment), *(x + w for x, y, w, h in labels)])
    bottom = max([bottom, *(p[1] for segment in used for p in segment), *(y + h for x, y, w, h in labels)])
    if "at" not in legend:
        legend["at"] = [32, bottom + 6]
    lx, ly = point(legend["at"])
    rows = len(
        {
            (
                e["relation"],
                e.get("label") or relations[e["relation"]][1],
                e.get("certainty", "reported"),
                number(e.get("line_width", 2)),
            )
            for e in spec["edges"]
        }
    )
    spacing = number(legend.get("row_height", 32))
    if rows and any(
        overlap((lx, ly - 13, legend_width + 62, rows * spacing), o, 3) for o in boxes + labels
    ):
        warnings.append("legend: pinned legend overlaps diagram, move legend.at or let layout place it")
    need_w = max(360.0, right + 24, lx + legend_width + 84)
    need_h = max(220.0, bottom + 12, ly + max(1, rows) * spacing + 20)
    if view:
        pinned_w, pinned_h = map(positive, view)
        final_w, final_h = max(pinned_w, need_w), max(pinned_h, need_h)
        if (final_w, final_h) != (pinned_w, pinned_h):
            spec["view"] = [final_w, final_h]
            warnings.append(
                f"canvas expanded from {pinned_w:g}x{pinned_h:g} to "
                f"{final_w:g}x{final_h:g} to keep every object inside the artboard"
            )
    else:
        final_w, final_h = need_w, need_h
        spec["view"] = [final_w, final_h]
    if "height_mm" in spec:
        spec["height_mm"] = positive(spec.get("width_mm", 180)) * final_h / final_w
    pt = body * positive(spec.get("width_mm", 180)) / final_w * 72 / 25.4
    if pt < 6.0:
        warnings.append(
            f"smallest label renders at {pt:.1f} pt on {positive(spec.get('width_mm', 180)):g} mm; "
            f"reduce entities per panel or increase width_mm"
        )
    return {
        "mode": "auto",
        "canvas": [round(final_w, 3), round(final_h, 3)],
        "body_pt": round(pt, 2),
        "columns": columns,
        "nodes": {
            k: {"bounds": box(n), "origin": "explicit" if k in fixed else "auto-layout"}
            for k, n in nodes.items()
        },
        "edges": routes,
    }, warnings
