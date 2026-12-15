"""Compose independent panels. Child records retain their own coordinate systems."""

from collections import defaultdict
from copy import deepcopy
from math import ceil, sqrt
from pathlib import Path
from tempfile import TemporaryDirectory
import re
import xml.etree.ElementTree as ET

from figure_io import digest
from figure_model import NS, INK, build, positive, svg, text
from pathway import compile_pathway, verify_sources
from visual_encoding import verify


def position(panels, columns):
    cells = {}
    for child in panels:
        key = child["id"]
        if not re.fullmatch(r"[A-Za-z0-9_]+", key) or key in cells:
            raise ValueError(f"invalid or duplicate panel id {key!r}")
        cells[key] = None
        if "row" in child or "col" in child:
            cell = child["row"], child["col"]
            if any(type(n) != int or n < 0 for n in cell) or cell in cells.values():
                raise ValueError(f"{key}: give distinct nonnegative integer row and col")
            cells[key] = cell
    cursor = 0
    for key, cell in cells.items():
        if cell is None:
            while divmod(cursor, columns) in cells.values():
                cursor += 1
            cells[key] = divmod(cursor, columns)
    return cells


def offsets(sizes):
    locations = {}
    pos = 0
    for key in sorted(sizes):
        locations[key] = pos
        pos += sizes[key] + 16
    return locations, pos - 16


def scope_ids(root, prefix):
    ids = [e.get("id") for e in root.iter() if e.get("id")]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{prefix}duplicate SVG ID")
    names = {key: prefix + key for key in ids}
    for el in root.iter():
        if "id" in el.attrib:
            el.set("id", names[el.get("id")])
        for attr, val in el.items():
            if attr.endswith("href") and val.startswith("#"):
                el.set(attr, "#" + names[val[1:]])
            elif "url(#" in val:
                el.set(attr, re.sub(r"url\(#([^)]+)\)", lambda m: "url(#" + names[m[1]] + ")", val))
    return names


def scoped_mapping(local, names):
    mapping = deepcopy(local)
    mapping["id"] = names[local["id"]] if local["id"] in names else names[local["id"] + "-title"][:-6]
    if local.get("kind") == "visual_encoding":
        for row in mapping["records"]:
            row["id"] = names[row["id"]]
            if "bin" in row:
                row["bin"] = names[row["bin"]]
        if isinstance(mapping["scale"], list):
            for entry in mapping["scale"]:
                entry["id"] = names[entry["id"]]
    else:
        for item in mapping.get("series", []) + mapping.get("comparisons", []):
            item["id"] = names[item["id"]]
            for endpoint in item.get("rows", []) + [item.get("left", {}), item.get("right", {})]:
                if "svg_id" in endpoint:
                    endpoint["svg_id"] = names[endpoint["svg_id"]]
    return mapping


def render_panels(spec, directory, output):
    children = spec["panels"]
    if not isinstance(children, list) or not children:
        raise ValueError("panels must be a nonempty array")
    columns = spec.get("columns", ceil(sqrt(len(children))))
    if type(columns) != int or columns < 1:
        raise ValueError("columns must be a positive integer")
    cells = position(children, columns)
    sources = dict(spec.get("sources", {}))
    for child in children:
        for key, source in child.get("sources", {}).items():
            if key in sources and sources[key] != source:
                raise ValueError(f"panel {child['id']}: use distinct source IDs for conflicting {key}")
            sources[key] = source
    audit = dict(
        source=output.name,
        panels={},
        sources=sources,
        elements={},
        entities={},
        relationships={},
        data_mapping=[],
        warnings=[],
        uncertainties=list(spec.get("uncertainties", [])),
    )
    heights, widths = defaultdict(float), defaultdict(float)
    objects = []
    with TemporaryDirectory() as tmp:
        for index, child in enumerate(children):
            pid = child["id"]
            row, col = cells[pid]
            sub = {k: spec[k] for k in ("font", "width_mm", "target_pt") if k in spec}
            sub.update(deepcopy(child))
            sub["sources"] = deepcopy(sources)
            if "chart" in sub:
                if "charts" in sub:
                    raise ValueError(f"{pid}: use chart or charts")
                sub["charts"] = [sub.pop("chart")]
            temp = Path(tmp) / f"part{index}.svg"
            if "nodes" in sub:
                sub.setdefault("layout", "auto")
                sub.setdefault("edges", [])
                record = compile_pathway(sub, directory, temp)
            else:
                issues = verify_sources(sub, directory)
                record = build(sub, directory, temp)
                record["warnings"].extend(issues)
            part = ET.parse(temp).getroot()
            _, _, w, h = map(float, part.get("viewBox").split())
            widths[col] = max(widths[col], w + 28)
            heights[row] = max(heights[row], h + 48)
            names = scope_ids(part, "p" + pid + "-")
            objects.append((pid, child.get("label", pid), part))
            record["id_map"] = names
            record["view"] = [w, h]
            record["standalone_sha256"] = record.pop("sha256")
            record.pop("source")
            audit["sources"].update(record.pop("sources"))
            audit["panels"][pid] = record
            audit["warnings"].extend(f"{pid}: {m}" for m in record["warnings"])
            for item in record.get("conflicts", []):
                audit.setdefault("conflicts", []).append(dict(item, id=names[item["id"]]))
            audit["uncertainties"].extend(dict(panel=pid, issue=m) for m in record["uncertainties"])
            for field in ("entities", "relationships", "elements"):
                for key, item in record.get(field, {}).items():
                    value = dict(item, panel=pid)
                    for attr in ("parent", "membrane", "derived_from", "from", "to"):
                        if attr in value:
                            value[attr] = names[value[attr]]
                    for attr in ("allowed_regions", "members"):
                        if isinstance(value.get(attr), list):
                            value[attr] = [
                                names.get(n, n) if isinstance(n, str) else n for n in value[attr]
                            ]
                    audit[field][names[key]] = value
            audit["data_mapping"].extend(scoped_mapping(m, names) for m in record["data_mapping"])
    left, width = offsets(widths)
    top, height = offsets(heights)
    mm = positive(spec.get("width_mm", 180))
    root = ET.Element(
        f"{{{NS}}}svg",
        dict(
            version="1.1",
            viewBox=f"0 0 {width:g} {height:g}",
            width=f"{mm:g}mm",
            height=f"{mm * height / width:.8g}mm",
        ),
    )
    svg(root, "title").text = spec.get("title", "")
    svg(root, "rect", width=width, height=height, fill="white")
    for pid, label, part in objects:
        row, col = cells[pid]
        x, y = left[col] + 14, top[row] + 38
        panel = audit["panels"][pid]
        panel.update(translate=[x, y], row=row, col=col)
        group = svg(root, "g", id="panel-" + pid, transform=f"translate({x:g} {y:g})")
        group.set(f"{{{INK}}}groupmode", "layer")
        group.set(f"{{{INK}}}label", pid)
        text(group, label, 0, -10, size=24, weight="bold")
        group.extend(list(part))
        sizes = [
            float(el.get("font-size", 16))
            for el in part.iter(f"{{{NS}}}text")
            if float(el.get("font-size", 16)) >= 12
        ]
        if sizes:
            pt = min(sizes) * mm * 72 / 25.4 / width
            panel["composed_body_pt"] = round(pt, 2)
            if pt < 6:
                audit["warnings"].append(
                    f"{pid}: {pt:.1f} pt after composition, reduce columns or increase width_mm"
                )
    output.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(root).write(output, encoding="utf-8", xml_declaration=True)
    verify(output, audit["data_mapping"])
    audit["sha256"] = digest(output)
    return audit
