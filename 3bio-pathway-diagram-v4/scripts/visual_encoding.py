"""Bind source table values to SVG properties using discrete or linear scales."""

import csv
import re
import xml.etree.ElementTree as ET

from figure_model import NS, box, number, paint, point, positive


def read_rows(source, columns, value_column):
    with source.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, delimiter="\t" if source.suffix.lower() == ".tsv" else ",")
        names = reader.fieldnames or []
        if len(set(names)) != len(names) or not set([*columns, value_column]) <= set(names):
            raise ValueError(f"{source.name}: check column names and duplicate headers")
        rows = {}
        for row in reader:
            if None in row or None in row.values():
                raise ValueError(f"{source.name}:{reader.line_num}: wrong column count")
            key = tuple(row[col].strip() for col in columns)
            if not all(key) or key in rows:
                raise ValueError(f"{source.name}:{reader.line_num}: missing or ambiguous key {key}")
            rows[key] = (reader.line_num, row[value_column].strip())
        return rows


def interpolate(scale, value):
    lo, hi = map(number, scale["domain"])
    left, right = scale["range"]
    if lo >= hi or not lo <= value <= hi:
        raise ValueError(f"{value} outside declared scale [{lo:g}, {hi:g}]")
    t = (value - lo) / (hi - lo)
    rgb = [round((1 - t) * int(left[i : i + 2], 16) + t * int(right[i : i + 2], 16)) for i in (1, 3, 5)]
    return "#" + "".join(f"{v:02X}" for v in rgb)


def linear(spec, rule, rows, targets, assigned, join):
    rid, source, scale = rule["id"], rule["source"], rule["scale"]
    if rule["channel"] != "fill" or scale.get("kind") != "linear" or "bins" in rule:
        raise ValueError(f"{rid}: use a linear fill scale or discrete bins")
    lo, hi = map(number, scale["domain"])
    left, right = scale["range"]
    colors = [left, right] + ([scale["missing"]] if "missing" in scale else [])
    if (
        lo >= hi
        or not all(re.fullmatch("#[0-9A-Fa-f]{6}", c) for c in colors)
        or len(set(c.lower() for c in colors)) != len(colors)
    ):
        raise ValueError(f"{rid}: supply increasing bounds and distinct #RRGGBB colors")
    x, y = point(rule["legend_at"])
    width, height = spec.get("view", [1000, 620])
    if min(x, y - 18) < 0 or (spec.get("layout") != "auto" and (x + 224 > width or y + 90 > height)):
        raise ValueError(f"{rid}: reserve space for the linear scale")
    records = []
    for tid in rule.get("targets", list(targets)):
        if (tid, "fill") in assigned:
            raise ValueError(f"{tid}: overlapping encodings for fill")
        assigned.add((tid, "fill"))
        node = targets[tid]
        key = tuple(str(node[field]).strip() for field in join)
        if key not in rows:
            raise ValueError(f"{rid}: missing join key for {tid} {key}")
        line, raw = rows[key]
        if not raw and "missing" not in scale:
            raise ValueError(f"{rid}: missing measurement for {tid}, declare scale.missing")
        value = number(raw) if raw else None
        style = interpolate(scale, value) if raw else scale["missing"]
        node["fill"] = style
        if source not in node["refs"]:
            node["refs"].append(source)
        records.append(dict(id=tid, join_key=key, line=line, raw=raw, value=value, style=style))
    spec.setdefault("gradients", []).append(
        dict(id=rid, x=x, y=y, refs=[source], label=rule["title"], scale=scale)
    )
    return dict(
        kind="visual_encoding",
        id=rid,
        channel="fill",
        source=source,
        join=join,
        column=rule["column"],
        title=rule["title"],
        scale=scale,
        records=records,
    )


def verify_linear(groups, mapping):
    rid, scale = mapping["id"], mapping["scale"]
    group = groups[rid]
    grad = groups[rid + "-gradient"]
    stops = [(el.get("offset"), el.get("stop-color")) for el in grad]
    bar = encoded_shape(group, "swatch", ("rect",))
    lo, hi = map(number, scale["domain"])
    ticks = [el.text for el in group if el.get("data-role") == "tick"]
    if (
        stops != list(zip(["0%", "100%"], scale["range"]))
        or bar.get("fill") != f"url(#{rid}-gradient)"
        or ticks != [f"{lo + (hi - lo) * i / 4:g}" for i in range(5)]
        or "".join(group.find("./*[@data-role='title']").itertext()) != mapping["title"]
    ):
        raise ValueError(f"{rid}: linear scale legend differs")
    if "missing" in scale:
        check_shape(encoded_shape(group, "missing", ("rect",)), "fill", scale["missing"], mapping)
    for row in mapping["records"]:
        style = interpolate(scale, number(row["raw"])) if row["raw"] else scale["missing"]
        if style != row["style"]:
            raise ValueError(f"{row['id']}: incorrect linear interpolation")
        check_shape(
            encoded_shape(groups[row["id"]], "body", ("rect", "ellipse", "polygon")), "fill", style, mapping
        )


def arrange_scales(spec, mappings):
    """Position generated legends below automatic layouts unless deliberately pinned."""
    if not mappings or spec.get("layout") != "auto":
        return
    w, h = spec["view"]
    for mapping in mappings:
        rid = mapping["id"]
        x, y = mapping["legend_at"]
        if mapping.pop("auto_position"):
            delta = h + 24 - y
            for item in spec.get("geometry", []):
                if item["id"] in mapping["samples"]:
                    for attr in ("y", "y1", "y2"):
                        if attr in item["attrs"]:
                            item["attrs"][attr] += delta
            for item in spec.get("labels", []) + spec.get("gradients", []):
                if item["id"] in {rid, rid + "-title", *(k + "-label" for k in mapping["samples"])}:
                    item["y"] += delta
            y += delta
            mapping["legend_at"] = [x, y]
        w = max(w, x + max(260, len(mapping["title"]) * 16 + 24))
        h = max(h, y + mapping.pop("legend_height"))
        del mapping["samples"]
    spec["view"] = [w, h]


def encode(spec, directory):
    audit = []
    assigned = set()
    rules = spec.get("encodings", [])
    if isinstance(rules, dict):
        rules = [dict(rule, channel=key) for key, rule in rules.items()]
    for rule in rules:
        rid, channel = rule["id"], rule["channel"]
        if channel not in {"fill", "node_size", "edge_width"}:
            raise ValueError(f"{rid}: unsupported channel {channel}")
        target_list = spec["edges" if channel == "edge_width" else "nodes"]
        targets = {item["id"]: item for item in target_list}
        join = rule.get("join", {"id": "id"})
        if not join:
            raise ValueError(f"{rid}: supply at least one join field")
        source_id = rule["source"]
        rows = read_rows(directory / spec["sources"][source_id]["file"], join.values(), rule["column"])
        auto_position = "legend_at" not in rule and spec.get("layout") == "auto"
        if auto_position:
            rule["legend_at"] = [32, 24]
        if "scale" in rule:
            mapping = linear(spec, rule, rows, targets, assigned, join)
            if spec.get("layout") == "auto":
                mapping.update(
                    auto_position=auto_position, samples=[], legend_height=108, legend_at=rule["legend_at"]
                )
            audit.append(mapping)
            continue
        bins = rule["bins"]
        limits = [number(b["max"]) for b in bins]
        minimum = number(rule["min"])
        if not limits or limits != sorted(set(limits)) or minimum > limits[0]:
            raise ValueError(f"{rid}: invalid scale bounds")
        styles = [paint(b["style"]) if channel == "fill" else positive(b["style"]) for b in bins]
        labels = []
        lower = minimum
        for index, (upper, bucket) in enumerate(zip(limits, bins)):
            interval = f"{'[' if index == 0 else '('}{lower:g}, {upper:g}]"
            labels.append(f"{interval} {bucket['label']}" if bucket.get("label") else interval)
            lower = upper
        if len(set(styles)) != len(styles) or len(set(labels)) != len(labels):
            raise ValueError(f"{rid}: each bin needs a distinct style and label")
        x, y = point(rule["legend_at"])
        width, height = spec.get("view", [1000, 620])
        step = (
            max(26, positive(rule["base_size"]) * max(styles) + 10)
            if channel == "node_size" and spec.get("layout") == "auto"
            else 26
        )
        if (
            x < 0
            or y < 16
            or (spec.get("layout") != "auto" and (x + 58 > width or y + 26 * len(bins) + 12 > height))
        ):
            raise ValueError(f"{rid}: reserve space for the data legend")
        title = rule["title"]
        spec.setdefault("labels", []).append(
            dict(id=rid + "-title", label=title, x=x, y=y, refs=[source_id])
        )
        scale = []
        for index, (label, style) in enumerate(zip(labels, styles)):
            sid = f"{rid}-bin-{index + 1}"
            cy = y + step * (index + 1)
            attrs = {"x": x, "y": cy - 7, "width": 16, "height": 14}
            symbol = dict(
                id=sid,
                role="swatch",
                tag="rect",
                attrs=attrs,
                refs=[source_id],
                layer="annotations",
                fill=style if channel == "fill" else "none",
            )
            if channel == "edge_width":
                symbol.update(
                    tag="line", attrs={"x1": x, "x2": x + 25, "y1": cy, "y2": cy}, line_width=style
                )
            elif channel == "node_size":
                side = positive(rule["base_size"]) * style
                symbol.update(attrs=dict(x=x, y=cy - side / 2, width=side, height=side))
            spec.setdefault("geometry", []).append(symbol)
            spec["labels"].append(
                dict(
                    id=sid + "-label",
                    label=label,
                    x=x + max(38, symbol["attrs"].get("width", 0) + 8),
                    y=cy + 4,
                    refs=[source_id],
                )
            )
            scale.append(dict(id=sid, label=label, maximum=limits[index], style=style))
        records = []
        for tid in rule.get("targets", list(targets)):
            if (tid, channel) in assigned:
                raise ValueError(f"{tid}: overlapping encodings for {channel}")
            assigned.add((tid, channel))
            item = targets[tid]
            key = tuple(str(item[field]).strip() for field in join)
            if key not in rows or rows[key][1] == "":
                raise ValueError(
                    f"{rid}: missing measurement for {tid} {key}; document missingness or select the measured subset"
                )
            line, raw = rows[key]
            value = number(raw)
            if not minimum <= value <= limits[-1]:
                raise ValueError(f"{tid}: {value} outside declared scale")
            idx = next(i for i, limit in enumerate(limits) if value <= limit)
            style = styles[idx]
            if channel == "fill":
                item["fill"] = style
            elif channel == "edge_width":
                item["line_width"] = style
            else:
                side = positive(rule["base_size"]) * style
                if "x" in item or spec.get("layout") != "auto":
                    cx, cy, w, h = box(item)
                    item.update(x=cx + (w - side) / 2, y=cy + (h - side) / 2)
                item.update(w=side, h=side)
            if source_id not in item["refs"]:
                item["refs"].append(source_id)
            records.append(
                dict(id=tid, join_key=key, line=line, raw=raw, value=value, bin=scale[idx]["id"])
            )
        audit.append(
            dict(
                kind="visual_encoding",
                id=rid,
                channel=channel,
                source=source_id,
                join=join,
                column=rule["column"],
                minimum=minimum,
                title=title,
                scale=scale,
                records=records,
                base_size=rule.get("base_size"),
            )
        )
        if spec.get("layout") == "auto":
            audit[-1].update(
                auto_position=auto_position,
                samples=[s["id"] for s in scale],
                legend_height=step * (len(scale) + 1) + 12,
                legend_at=rule["legend_at"],
            )
    return audit


def encoded_shape(group, role, tags):
    candidates = [el for el in group if el.get("data-role") == role]
    valid_tags = {f"{{{NS}}}{tag}" for tag in tags}
    if not candidates:
        # Version 1.1 nodes and legend samples did not carry explicit roles.
        candidates = [el for el in group if el.tag in valid_tags and not el.get("data-role")]
    if len(candidates) != 1 or candidates[0].tag not in valid_tags:
        raise ValueError(f"{group.get('id')}: expected one identifiable SVG {role}")
    return candidates[0]


def verify(svg_file, mappings):
    root = ET.parse(svg_file).getroot()
    groups = {e.get("id"): e for e in root.iter() if e.get("id")}
    for mapping in mappings:
        if mapping.get("kind") != "visual_encoding":
            continue
        channel = mapping["channel"]
        if isinstance(mapping["scale"], dict):
            verify_linear(groups, mapping)
            continue
        for entry in mapping["scale"]:
            sid = entry["id"]
            if "".join(groups[sid + "-label"].itertext()).strip() != entry["label"]:
                raise ValueError(f"{sid}: legend label differs")
            tags = ("line",) if channel == "edge_width" else ("rect",)
            check_shape(encoded_shape(groups[sid], "swatch", tags), channel, entry["style"], mapping)
        for row in mapping["records"]:
            entry = next((b for b in mapping["scale"] if number(row["raw"]) <= b["maximum"]), None)
            if entry is None or number(row["raw"]) < mapping["minimum"] or entry["id"] != row["bin"]:
                raise ValueError(f"{row['id']}: incorrect scale bin")
            group = groups[row["id"]]
            if channel == "edge_width":
                shape = encoded_shape(group, "shaft", ("polyline", "path"))
            else:
                shape = encoded_shape(group, "body", ("ellipse", "rect", "polygon"))
            check_shape(shape, channel, entry["style"], mapping)


def check_shape(shape, channel, style, mapping):
    if channel == "fill":
        valid = shape.get("fill") == style
    elif channel == "edge_width":
        valid = number(shape.get("stroke-width")) == style
    else:
        side = mapping["base_size"] * style
        if shape.tag == f"{{{NS}}}ellipse":
            valid = 2 * number(shape.get("rx")) == side == 2 * number(shape.get("ry"))
        elif shape.tag == f"{{{NS}}}polygon":
            xs, ys = zip(*(map(float, p.split(",")) for p in shape.get("points").split()))
            valid = all(abs(max(axis) - min(axis) - side) < 1e-6 for axis in (xs, ys))
        else:
            valid = number(shape.get("width")) == side == number(shape.get("height"))
    if not valid:
        raise ValueError(f"{channel}: SVG visual property differs from source mapping")
