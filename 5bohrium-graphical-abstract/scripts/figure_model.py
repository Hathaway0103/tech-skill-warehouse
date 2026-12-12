"""Render a small, inspectable diagram model to layered SVG."""

import csv
import math
import re
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path

from figure_io import digest, font_fallback_warning, needs_script_font

NS = "http://www.w3.org/2000/svg"
INK = "http://www.inkscape.org/namespaces/inkscape"
ET.register_namespace("", NS)
ET.register_namespace("inkscape", INK)
PALETTE = ("#146B8C", "#A64F1B", "#5C4D99", "#287557", "#8E315A", "#586374")
SHAPES = ("circle", "square", "diamond", "triangle", "cross", "ring")
ID = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]*\Z")
PAINT = re.compile(r"(#[0-9a-fA-F]{3,8}|[A-Za-z]+)\Z")


def svg(parent, tag, **attrs):
    return ET.SubElement(parent, f"{{{NS}}}{tag}", {k.replace("_", "-"): str(v) for k, v in attrs.items()})


def layer(root, label):
    element = svg(root, "g", id="layer-" + label.lower().replace(" ", "-"))
    element.set(f"{{{INK}}}groupmode", "layer")
    element.set(f"{{{INK}}}label", label)
    return element


def number(value):
    if isinstance(value, bool):
        raise ValueError(f"number required, got {value!r}")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"nonfinite number {value!r}")
    return result


def positive(value):
    result = number(value)
    if result <= 0:
        raise ValueError(f"positive number required, got {value!r}")
    return result


def paint(value):
    if not isinstance(value, str) or not PAINT.fullmatch(value):
        raise ValueError(f"invalid paint {value!r}")
    return value


def point(value):
    x, y = value
    return number(x), number(y)


def box(item):
    return number(item["x"]), number(item["y"]), positive(item["w"]), positive(item["h"])


def text(parent, label, x, y, *, size=16, anchor="start", weight="normal", fill="#152638"):
    lines = str(label).split("\n")
    element = svg(parent, "text", x=x, y=y, text_anchor=anchor, font_size=positive(size),
                  font_weight=weight, fill=fill)
    if len(lines) == 1:
        element.text = lines[0]
    else:
        for i, line in enumerate(lines):
            svg(element, "tspan", x=x, dy="0" if not i else "1.25em").text = line
    return element


def center(bounds):
    x, y, w, h = bounds
    return x + w / 2, y + h / 2


def anchor(bounds, toward, ellipse=False):
    cx, cy = center(bounds)
    _, _, w, h = bounds
    dx, dy = toward[0] - cx, toward[1] - cy
    if dx == dy == 0:
        raise ValueError("connector direction is undefined; provide via or explicit endpoints")
    scaled = (dx / (w / 2), dy / (h / 2))
    ratio = 1 / (math.hypot(*scaled) if ellipse else max(map(abs, scaled)))
    return round(cx + dx * ratio, 3), round(cy + dy * ratio, 3)


def terminal(parent, joint, toward, kind, line_width):
    # Explicit paths keep endpoint semantics in SVG renderers that omit markers.
    dx, dy = joint[0] - toward[0], joint[1] - toward[1]
    length = math.hypot(dx, dy)
    uv = dx / length, dy / length
    xv, yv = -uv[1], uv[0]
    span = max(4.8, line_width * 2.7)
    setback = max(10, line_width * 5.7) if kind != "inhibit" else max(2.2, line_width)
    x, y = (joint[0] - setback * uv[0], joint[1] - setback * uv[1])
    left = x + span * xv, y + span * yv
    right = x - span * xv, y - span * yv
    if kind == "inhibit":
        svg(parent, "line", x1=left[0], y1=left[1], x2=right[0], y2=right[1],
            stroke="#25394D", stroke_width=max(2, line_width))
    else:
        filled = kind == "arrow"
        svg(parent, "polygon" if filled else "polyline",
            points=" ".join(f"{a:g},{b:g}" for a, b in (left, joint, right)),
            fill="#25394D" if filled else "none", stroke="#25394D",
            stroke_width=line_width * 0.85, stroke_linejoin="round")
    return joint if kind == "open" else (x, y)


class Figure:
    def __init__(self, spec):
        self.spec = spec
        width, height = map(positive, spec.get("view", [1000, 620]))
        self.view = width, height
        width_mm = positive(spec.get("width_mm", 180))
        height_mm = positive(spec.get("height_mm", width_mm * height / width))
        if not math.isclose(width / height, width_mm / height_mm, rel_tol=0.005):
            raise ValueError("physical and viewBox aspect ratios must match")
        self.root = ET.Element(f"{{{NS}}}svg", {"version": "1.1", "viewBox": f"0 0 {width:g} {height:g}",
                                               "width": f"{width_mm:.8g}mm", "height": f"{height_mm:.8g}mm",
                                               "font-family": spec.get("font", "sans-serif")})
        title = spec.get("title", "")
        svg(self.root, "title").text = title
        bg = layer(self.root, "Background")
        svg(bg, "rect", width=width, height=height, fill=paint(spec.get("background", "white")))
        self.regions = layer(self.root, "Regions")
        self.links = layer(self.root, "Relationships")
        self.entities = layer(self.root, "Entities")
        self.chart_layer = layer(self.root, "Data")
        self.labels = layer(self.root, "Annotations")
        self.sources = spec.get("sources", {})
        for key, source in self.sources.items():
            if not isinstance(source, dict) or not source.get("file") or not source.get("locator"):
                raise ValueError(f"source {key} needs file and locator")
        self.ids = {el.get("id") for el in self.root.iter() if el.get("id")}
        self.evidence = {}
        self.tables = []
        self.warnings = []
        self.layout_review = []

    def flag_layout(self, ids, reason):
        self.layout_review.append({"objects": list(ids), "reason": reason})
        self.warnings.append(f"{' / '.join(ids)}: {reason}")

    def group(self, parent, item):
        item_id = item["id"]
        if not ID.fullmatch(item_id) or item_id in self.ids:
            raise ValueError(f"invalid or duplicate SVG id {item_id!r}")
        refs = item.get("refs", [])
        if not isinstance(refs, list) or any(ref not in self.sources for ref in refs):
            raise ValueError(f"{item_id}: refs must list declared source IDs")
        if not refs and not item.get("decorative", False):
            raise ValueError(f"{item_id}: add evidence refs, or mark visual furniture decorative")
        entry = {"refs": refs, "label": item.get("label", ""), "decorative": item.get("decorative", False)}
        if "note" in item:
            entry["note"] = item["note"]
        self.ids.add(item_id)
        self.evidence[item_id] = entry
        return svg(parent, "g", id=item_id)

    def draw_box(self, parent, item, bounds):
        x, y, w, h = bounds
        is_region = parent is self.regions
        group = self.group(parent, item)
        attrs = {"fill": paint(item.get("fill", "#F1F6FA")), "stroke": paint(item.get("stroke", "#688397")),
                 "stroke_width": positive(item.get("line_width", 1.4))}
        if item.get("dash"):
            attrs["stroke_dasharray"] = "6 5"
        shape = item.get("shape", "rect")
        if shape == "ellipse":
            cx, cy = center(bounds)
            svg(group, "ellipse", cx=cx, cy=cy, rx=w / 2, ry=h / 2, **attrs)
        elif shape == "rect":
            svg(group, "rect", x=x, y=y, width=w, height=h, rx=number(item.get("radius", 10)), **attrs)
        else:
            raise ValueError(f"{item['id']}: unsupported box shape {shape}")
        label = item.get("label", "")
        if label:
            size = positive(item.get("size", 14 if is_region else 17))
            rows = label.split("\n")
            if is_region:
                text(group, label, x + 12, y + size + 5, size=size, weight="bold")
            else:
                baseline = y + h / 2 + size * (0.34 - 0.625 * (len(rows) - 1))
                text(group, label, x + w / 2, baseline, size=size, anchor="middle")
                if size * 1.25 * len(rows) > h:
                    self.flag_layout([item["id"]], "text may exceed node height")
        if x < 0 or y < 0 or x + w > self.view[0] or y + h > self.view[1]:
            self.flag_layout([item["id"]], "box extends beyond canvas")
        self.evidence[item["id"]]["bounds"] = list(bounds)
        if "parent" in item:
            self.evidence[item["id"]]["parent"] = item["parent"]

    def draw_edge(self, edge, nodes):
        group = self.group(self.links, edge)
        src = edge["from"]
        dst = edge["to"]
        if src not in nodes or dst not in nodes:
            raise ValueError(f"{edge['id']}: from and to must refer to nodes")
        start, src_shape = nodes[src]
        end, dst_shape = nodes[dst]
        via = [point(value) for value in edge.get("via", [])]
        start_point = point(edge["start"]) if "start" in edge else anchor(start, via[0] if via else center(end), src_shape == "ellipse")
        end_point = point(edge["end"]) if "end" in edge else anchor(end, via[-1] if via else center(start), dst_shape == "ellipse")
        route = [start_point, *via, end_point]
        if any(a == b for a, b in zip(route, route[1:])):
            raise ValueError(f"{edge['id']}: connector has a zero-length segment")
        kind = edge["kind"]
        ends = {"activate": "arrow", "flow": "arrow", "inhibit": "inhibit",
                "inferred": "open", "reversible": "open", "association": None}
        if kind not in ends:
            raise ValueError(f"{edge['id']}: unsupported relationship kind {kind}")
        line_width = positive(edge.get("line_width", 2))
        if (ends[kind] or kind == "reversible") and math.dist(route[-1], route[-2]) < line_width * 6:
            self.warnings.append(f"{edge['id']}: short final segment may obscure the endpoint")
        shaft = route.copy()
        if ends[kind]:
            shaft[-1] = terminal(group, route[-1], route[-2], ends[kind], line_width)
        if kind == "reversible":
            shaft[0] = terminal(group, route[0], route[1], "open", line_width)
        attrs = {"points": " ".join(f"{x:g},{y:g}" for x, y in shaft), "fill": "none",
                 "stroke": "#25394D", "stroke_width": line_width, "stroke_linejoin": "round"}
        if kind == "inferred" or edge.get("dash"):
            attrs["stroke_dasharray"] = "6 5"
        svg(group, "polyline", **attrs)
        if edge.get("label"):
            if "label_at" in edge:
                x, y = point(edge["label_at"])
            else:
                a, b = max(zip(route, route[1:]), key=lambda segment: math.dist(*segment))
                x, y = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2 - 8
            text(group, edge["label"], x, y, size=edge.get("size", 13), anchor="middle")
        self.evidence[edge["id"]].update(**{"from": src, "to": dst, "kind": kind})

    def annotate(self, item):
        group = self.group(self.labels, item)
        x, y = point([item["x"], item["y"]])
        size = positive(item.get("size", 16))
        lines = str(item["label"]).split("\n")
        # Coarse preflight until the selected font is measured in the exported PDF.
        width = max(sum(1 if unicodedata.east_asian_width(c) in {"F", "W"} else 0.55
                        for c in line) for line in lines) * size
        left = x - width * {"end": 1, "middle": 0.5}.get(item.get("anchor"), 0)
        if left < 0 or left + width > self.view[0] or y - size < 0 or y + size * (0.25 + 1.25 * (len(lines) - 1)) > self.view[1]:
            self.flag_layout([item["id"]], "estimated label bounds cross canvas; inspect the rendered text")
        text(group, item["label"], x, y, size=item.get("size", 16), anchor=item.get("anchor", "start"),
             weight="bold" if item.get("bold") else "normal", fill=paint(item.get("fill", "#152638")))

    def geometry(self, item):
        target = {"regions": self.regions, "entities": self.entities, "annotations": self.labels}[item.get("layer", "entities")]
        group = self.group(target, item)
        tag = item["tag"]
        allow = {"path": {"d"}, "polygon": {"points"}, "polyline": {"points"},
                 "line": {"x1", "y1", "x2", "y2"}, "circle": {"cx", "cy", "r"},
                 "ellipse": {"cx", "cy", "rx", "ry"}, "rect": {"x", "y", "width", "height", "rx", "ry"}}
        if tag not in allow:
            raise ValueError(f"unsupported geometry {tag}")
        attrs = {"fill": paint(item.get("fill", "none")), "stroke": paint(item.get("stroke", "#25394D")),
                 "stroke_width": positive(item.get("line_width", 1.5))}
        for key, value in item["attrs"].items():
            if key not in allow[tag]:
                raise ValueError(f"unsupported {tag} attribute {key}")
            attrs[key] = value if key in {"d", "points"} else number(value)
        svg(group, tag, **attrs)


def draw_marker(parent, x, y, shape, color, size=5):
    if shape == "circle" or shape == "ring":
        fill = color if shape == "circle" else "white"
        svg(parent, "circle", cx=x, cy=y, r=size, fill=fill, stroke=color, stroke_width=1.4)
    elif shape == "square":
        svg(parent, "rect", x=x-size, y=y-size, width=2*size, height=2*size, fill=color)
    elif shape == "diamond":
        svg(parent, "polygon", points=f"{x},{y-size} {x+size},{y} {x},{y+size} {x-size},{y}", fill=color)
    elif shape == "triangle":
        svg(parent, "polygon", points=f"{x},{y-size} {x+size},{y+size} {x-size},{y+size}", fill=color)
    elif shape == "cross":
        svg(parent, "path", d=f"M{x-size},{y} H{x+size} M{x},{y-size} V{y+size}",
            fill="none", stroke=color, stroke_width=2)
    else:
        raise ValueError(f"unsupported marker {shape}")


def error_columns(series):
    config = series["error"]
    if not isinstance(config, dict) or not isinstance(config.get("label"), str) or not config["label"].strip():
        raise ValueError(f"{series['id']}: error.label must describe the sourced interval (e.g. SEM or 95% CI)")
    keys = {"delta": ("column",), "bounds": ("low_column", "high_column")}.get(config.get("mode"))
    if not keys or any(not isinstance(config.get(k), str) or not config[k].strip() for k in keys):
        raise ValueError(f"{series['id']}: error requires delta/column or bounds/low_column/high_column")
    return [config[k] for k in keys]


def read_interval(row, columns, y, missing_tokens, allow_gap, location):
    raw = {col: row[col].strip() for col in columns}
    absent = [col for col, value in raw.items() if value in missing_tokens]
    if absent:
        if not allow_gap:
            raise ValueError(f"{location}: missing interval data in {absent}")
        return {"raw": raw, "missing_columns": absent}
    try:
        values = [number(raw[col]) for col in columns]
        if len(columns) == 1:
            delta = values[0]
            if delta < 0:
                raise ValueError("error delta must be nonnegative")
            low, high = number(y - delta), number(y + delta)
        else:
            low, high = values
            if low > high:
                raise ValueError("lower bound exceeds upper bound")
    except ValueError as exc:
        raise ValueError(f"{location}: {columns}: {exc}") from exc
    return {"raw": raw, "low": low, "high": high}


def read_series(chart, directory):
    series = chart["series"]
    if not series or len({s["id"] for s in series}) != len(series):
        raise ValueError("chart series must have unique IDs")
    source = (directory / chart["file"]).resolve()
    separator = chart.get("delimiter", "\t" if source.suffix.lower() == ".tsv" else ",")
    expected = {chart["x_column"], *(s["column"] for s in series)}
    errors = {s["id"]: error_columns(s) for s in series if "error" in s}
    for columns in errors.values():
        expected.update(columns)
    missing_tokens = {"", *chart.get("missing_values", [])}
    group_col = chart.get("group_column")
    if group_col:
        expected.add(group_col)
    values = {s["id"]: [] for s in series}
    observed_groups = set()
    kept = {"x": {}, "missing": []}
    with source.open(encoding=chart.get("encoding", "utf-8-sig"), newline="") as stream:
        reader = csv.DictReader(stream, delimiter=separator)
        if not reader.fieldnames or not expected.issubset(reader.fieldnames):
            raise ValueError(f"{source.name}: missing table columns {sorted(expected - set(reader.fieldnames or []))}")
        if len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise ValueError(f"{source.name}: duplicate headers")
        for row in reader:
            line = reader.line_num
            if None in row or any(value is None for value in row.values()):
                raise ValueError(f"{source.name}:{line}: column count differs from header")
            raw_x = row[chart["x_column"]].strip()
            if not raw_x:
                raise ValueError(f"{source.name}:{line}: empty x value")
            try:
                x = number(raw_x) if chart.get("x_kind", "numeric") == "numeric" else raw_x
            except ValueError as exc:
                raise ValueError(f"{source.name}:{line}: {chart['x_column']}: {exc}") from exc
            kept["x"].setdefault(x, raw_x)
            group = row[group_col].strip() if group_col else None
            observed_groups.add(group)
            for item in series:
                if group_col and group != item.get("group"):
                    continue
                column = item["column"]
                raw_y = row[column].strip()
                entry = {"x": x, "x_raw": raw_x, "y_raw": raw_y, "csv_line": line}
                if raw_y in missing_tokens:
                    if chart.get("missing", "error") != "gap":
                        raise ValueError(f"{source.name}:{line}: missing value in {column}")
                    entry["y"] = None
                    kept["missing"].append({"line": line, "column": column, "raw": raw_y})
                else:
                    try:
                        entry["y"] = number(raw_y)
                    except ValueError as exc:
                        raise ValueError(f"{source.name}:{line}: {column}: {exc}") from exc
                    if item["id"] in errors:
                        interval = read_interval(row, errors[item["id"]], entry["y"], missing_tokens,
                                                 chart.get("missing") == "gap", f"{source.name}:{line}")
                        entry["error"] = interval
                        for col in interval.get("missing_columns", []):
                            kept["missing"].append({"line": line, "column": col, "raw": interval["raw"][col]})
                values[item["id"]].append(entry)
    if group_col and observed_groups != {s.get("group") for s in series}:
        raise ValueError(f"group categories and legend differ: {sorted(str(x) for x in observed_groups)} in data")
    return source, values, kept


def bounds(values, override, include_zero=False):
    lo, hi = min(values), max(values)
    if include_zero:
        lo, hi = min(lo, 0), max(hi, 0)
    if override is not None:
        lower, upper = map(number, override)
        if lower >= upper or not (lower <= lo <= hi <= upper):
            raise ValueError("axis domain must be increasing and cover source values")
        return lower, upper
    if lo == hi:
        step = abs(lo) * 0.1 or 1
        return lo - step, hi + step
    padding = (hi - lo) * 0.06
    return (lo if include_zero and lo == 0 else lo - padding,
            hi if include_zero and hi == 0 else hi + padding)


def axis_ticks(domain, override):
    lo, hi = domain
    if override is not None:
        ticks = list(map(number, override))
        if not ticks or ticks != sorted(set(ticks)) or ticks[0] < lo or ticks[-1] > hi:
            raise ValueError("axis ticks must be ordered, unique and inside the domain")
        return ticks
    step = (hi - lo) / 5
    decade = 10 ** math.floor(math.log10(step))
    increment = min((1, 2, 2.5, 5, 10), key=lambda x: abs(x - step / decade)) * decade
    return [i * increment for i in range(math.ceil(lo / increment), math.floor(hi / increment) + 1)]


def draw_chart(figure, chart, directory):
    kind = chart["kind"]
    x_kind = chart.get("x_kind", "numeric")
    if kind not in {"bar", "line", "scatter"} or x_kind not in {"numeric", "category"}:
        raise ValueError("invalid chart kind or x_kind")
    if kind == "bar" and x_kind != "category":
        raise ValueError("grouped bars require a categorical x axis")
    source, rows, info = read_series(chart, directory)
    group = figure.group(figure.chart_layer, chart)
    x0, y0, w, h = box(chart)
    x1, y1 = x0 + w, y0 + h
    ys = [row["y"] for entries in rows.values() for row in entries if row["y"] is not None]
    for entries in rows.values():
        for row in entries:
            interval = row.get("error", {})
            if "low" in interval:
                ys.extend((interval["low"], interval["high"]))
    if not ys:
        raise ValueError("chart contains no numeric values")
    y_domain = bounds(ys, chart.get("y_domain"), kind == "bar")
    y_pos = lambda y: y1 - h * (y - y_domain[0]) / (y_domain[1] - y_domain[0])
    x_keys = list(info["x"])
    if x_kind == "category":
        categories = chart.get("categories", x_keys)
        if len(set(categories)) != len(categories) or set(categories) != set(x_keys):
            raise ValueError("explicit categories and observed categories must match exactly")
        x_positions = {key: x0 + w * (i + 0.5) / len(categories) for i, key in enumerate(categories)}
        x_pos = x_positions.__getitem__
        xticks = [(key, key) for key in categories]
        x_domain = None
    else:
        x_domain = bounds(x_keys, chart.get("x_domain"))
        x_pos = lambda x: x0 + w * (x - x_domain[0]) / (x_domain[1] - x_domain[0])
        xticks = [(tick, f"{tick:g}") for tick in axis_ticks(x_domain, chart.get("x_ticks"))]
    for tick in axis_ticks(y_domain, chart.get("y_ticks")):
        y = y_pos(tick)
        svg(group, "line", x1=x0, y1=y, x2=x1, y2=y, stroke="#DAE3EA")
        text(group, f"{tick:g}", x0 - 8, y + 4, size=12, anchor="end")
    svg(group, "path", d=f"M{x0},{y0} V{y1} H{x1}", fill="none", stroke="#25394D", stroke_width=1.3)
    if kind == "bar" and y_domain[0] < 0 < y_domain[1]:
        svg(group, "line", x1=x0, y1=y_pos(0), x2=x1, y2=y_pos(0), stroke="#25394D")
    for key, label in xticks:
        text(group, label, x_pos(key), y1 + 20, size=12, anchor="middle")
    x_label = chart["x_label"]
    y_label = chart["y_label"]
    text(group, x_label, (x0 + x1) / 2, y1 + 43, size=15, anchor="middle")
    ax = x0 - number(chart.get("y_label_offset", 57))
    ay = (y0 + y1) / 2
    text(group, y_label, ax, ay, size=15, anchor="middle").set("transform", f"rotate(-90 {ax} {ay})")

    legend_x, legend_y = point(chart.get("legend_at", [x1 + 22, y0 + 10]))
    seen = set()
    recorded = []
    for i, series in enumerate(chart["series"]):
        series_id = f"{chart['id']}.{series['id']}"
        color = paint(series.get("color", PALETTE[i % len(PALETTE)]))
        shape = series.get("marker", SHAPES[i % len(SHAPES)])
        dash = series.get("dash", "")
        if dash and not re.fullmatch(r"[0-9 .,]+", dash):
            raise ValueError(f"invalid dash sequence: {dash}")
        key = color.lower() if kind == "bar" else (color.lower(), shape, dash if kind == "line" else "")
        if key in seen:
            raise ValueError("distinct series must have distinct visual mappings")
        seen.add(key)
        series_group = figure.group(group, dict(series, id=series_id, refs=series.get("refs", chart.get("refs", []))))
        entries = rows[series["id"]]
        if not any(row["y"] is not None for row in entries):
            raise ValueError(f"{series_id}: legend series has no plotted values")
        if kind != "scatter" and len({row["x"] for row in entries}) != len(entries):
            raise ValueError(f"{series_id}: duplicate x requires distinct series or scatter")
        if kind == "line":
            entries = sorted(entries, key=lambda row: x_pos(row["x"]))
        segments = []
        active = []
        for j, row in enumerate(entries):
            if row["y"] is None:
                if active:
                    segments.append(active)
                    active = []
                continue
            x, y = x_pos(row["x"]), y_pos(row["y"])
            mark = svg(series_group, "g", id=f"mark-{series_id}-{j+1}")
            if mark.get("id") in figure.ids:
                raise ValueError(f"duplicate SVG id {mark.get('id')}")
            figure.ids.add(mark.get("id"))
            row["svg_id"] = mark.get("id")
            svg(mark, "title").text = f"{row['x_raw']} · {row['y_raw']} (line {row['csv_line']})"
            if kind == "bar":
                slot = w / len(x_keys) * 0.72 / len(rows)
                left = x + (i - len(rows) / 2) * slot
                zero = y_pos(0)
                svg(mark, "rect", x=left + slot * 0.08, y=min(zero, y), width=slot * 0.84, height=abs(y-zero), fill=color)
                x = left + slot / 2
            interval = row.get("error", {})
            if "low" in interval:
                err_id = "error-" + row["svg_id"]
                if err_id in figure.ids:
                    raise ValueError(f"duplicate SVG id {err_id}")
                figure.ids.add(err_id)
                interval["svg_id"] = err_id
                top, bottom = y_pos(interval["high"]), y_pos(interval["low"])
                cap = min(4, slot * 0.32) if kind == "bar" else 4
                path = (f"M{x:g},{top:g} V{bottom:g} M{x-cap:g},{top:g} H{x+cap:g} "
                        f"M{x-cap:g},{bottom:g} H{x+cap:g}")
                svg(mark, "path", id=err_id, d=path, fill="none", stroke="#243344", stroke_width=1.5)
            if kind != "bar":
                draw_marker(mark, x, y, shape, color, 4)
                active.append((x, y))
        if active:
            segments.append(active)
        look = {"stroke": color, "stroke_width": 2, "fill": "none"}
        if dash:
            look["stroke_dasharray"] = dash
        if kind == "line":
            for segment in segments:
                if len(segment) > 1:
                    line = svg(series_group, "polyline", points=" ".join(f"{x:g},{y:g}" for x, y in segment), **look)
                    series_group.remove(line)
                    series_group.insert(0, line)
        lg = svg(series_group, "g", **{"class": "legend-entry"})
        ly = legend_y + i * number(chart.get("legend_step", 24))
        if kind == "bar":
            draw_marker(lg, legend_x, ly, "square", color)
        else:
            if kind == "line":
                svg(lg, "line", x1=legend_x - 9, y1=ly, x2=legend_x + 9, y2=ly, **look)
            draw_marker(lg, legend_x, ly, shape, color, 4)
        legend_label = series["label"]
        if "error" in series:
            legend_label += f" ({series['error']['label']})"
        text(lg, legend_label, legend_x + 15, ly + 4, size=13)
        recorded.append({"id": series_id, "label": series["label"], "column": series["column"],
                         "group": series.get("group"), "color": color, "marker": "square" if kind == "bar" else shape,
                         "dash": dash, "rows": entries})
        if "error" in series:
            recorded[-1].update(error=series["error"], legend_label=legend_label)
    if x0 < 0 or y0 < 0 or x1 > figure.view[0] or y1 + 43 > figure.view[1] or legend_x >= figure.view[0] or ly + 6 > figure.view[1]:
        figure.flag_layout([chart["id"]], "verify plot and legend margins")
    figure.tables.append({"id": chart["id"], "file": str(chart["file"]), "sha256": digest(source),
                          "x_column": chart["x_column"], "group_column": chart.get("group_column"),
                          "x_label": x_label, "y_label": y_label, "x_domain": x_domain, "y_domain": y_domain,
                          "x_ticks": xticks, "y_ticks": axis_ticks(y_domain, chart.get("y_ticks")),
                          "missing": info["missing"], "series": recorded})


def contains(outer, inner):
    x, y, w, h = outer
    a, b, c, d = inner
    return x <= a and y <= b and a + c <= x + w and b + d <= y + h


def build(spec, directory, output):
    figure = Figure(spec)
    regions = {item["id"]: box(item) for item in spec.get("regions", [])}
    nodes = {}
    for key, parent in (("regions", figure.regions), ("nodes", figure.entities)):
        for item in spec.get(key, []):
            bounds_value = box(item)
            figure.draw_box(parent, item, bounds_value)
            if key == "nodes":
                nodes[item["id"]] = bounds_value, item.get("shape", "rect")
            if "parent" in item:
                container = item["parent"]
                if container not in regions or container == item["id"] or not contains(regions[container], bounds_value):
                    raise ValueError(f"{item['id']}: must be placed inside region {container}")
    parent_map = {item["id"]: item["parent"] for item in spec.get("regions", []) if "parent" in item}
    for item_id in parent_map:
        visited = {item_id}
        ancestor = parent_map.get(item_id)
        while ancestor is not None:
            if ancestor in visited:
                raise ValueError(f"circular region containment at {ancestor}")
            visited.add(ancestor)
            ancestor = parent_map.get(ancestor)
    for i, (name, ((x, y, w, h), _)) in enumerate(nodes.items()):
        for other, ((a, b, c, d), _) in list(nodes.items())[i+1:]:
            if x < a + c and x + w > a and y < b + d and y + h > b:
                figure.flag_layout([name, other], "node boxes overlap")
    for item in spec.get("geometry", []):
        figure.geometry(item)
    for item in spec.get("edges", []):
        figure.draw_edge(item, nodes)
    for item in spec.get("charts", []):
        if (directory / item["file"]).resolve() == output.resolve():
            raise ValueError("SVG output cannot overwrite a data source")
        draw_chart(figure, item, directory)
    for item in spec.get("labels", []):
        figure.annotate(item)
    family = figure.root.get("font-family")
    fallback_samples = []
    for label in figure.root.iter(f"{{{NS}}}text"):
        label.set("font-family", family)
        run = "".join(label.itertext())
        if len(fallback_samples) < 4 and needs_script_font(run, family):
            fallback_samples.append(run[:48])
    if fallback_samples:
        figure.warnings.append(font_fallback_warning(fallback_samples))
    output.parent.mkdir(parents=True, exist_ok=True)
    ET.indent(figure.root, space="  ")
    ET.ElementTree(figure.root).write(output, encoding="utf-8", xml_declaration=True)
    return {"version": spec.get("version", "1"), "source": output.name, "sha256": digest(output),
            "sources": figure.sources, "elements": figure.evidence, "data_mapping": figure.tables,
            "warnings": figure.warnings, "layout_review": figure.layout_review,
            "uncertainties": spec.get("uncertainties", [])}
