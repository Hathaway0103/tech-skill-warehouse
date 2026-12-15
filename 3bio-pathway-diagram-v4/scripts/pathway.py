"""Compile a source-bound pathway specification into figure primitives."""

from layout import auto_layout, extent
from semantics import check, expand_transport
from visual_encoding import encode, verify, arrange_scales
from figure_io import digest
from figure_model import box, build, number, point

# Each entry fixes both the endpoint and the default on-figure verb.
RELATIONS = {
    "activate": ("activate", "activates"),
    "inhibit": ("inhibit", "inhibits"),
    "bind": ("association", "binds"),
    "associate": ("association", "associated with"),
    "modify": ("modification", "modifies"),
    "phosphorylate": ("phosphate", "phosphorylates"),
    "ubiquitinate": ("ubiquitin", "ubiquitinates"),
    "recruit": ("recruitment", "recruits"),
    "transport": ("transport", "moves to"),
    "substrate": ("flow", "consumed by"),
    "product": ("flow", "produces"),
    "catalyze": ("catalysis", "catalyzes"),
    "flow": ("flow", "flows to"),
    "reversible": ("reversible", "reversible"),
    "transcribe": ("flow", "transcribes"),
    "translate": ("flow", "translates"),
    "cleave": ("flow", "cleaves"),
    "degrade": ("flow", "degrades"),
    "dephosphorylate": ("dephosphate", "dephosphorylates"),
    "methylate": ("modification", "methylates"),
    "acetylate": ("modification", "acetylates"),
    "glycosylate": ("modification", "glycosylates"),
    "translocate": ("transport", "translocates"),
    "stabilize": ("flow", "stabilizes"),
}


def verify_sources(spec, directory):
    warnings = []
    for key, source in spec["sources"].items():
        path = directory / source["file"]
        if not path.is_file():
            raise ValueError(f"{key}: missing source {path}")
        actual = digest(path)
        if source.get("sha256", actual) != actual:
            raise ValueError(f"{key}: source version differs from declared hash")
        source["sha256"] = actual
        locator = source.get("locator")
        source["locator_verified"] = False
        source.pop("locator_issue", None)
        if isinstance(locator, str) and locator.strip():
            if len(locator.strip()) < 4:
                warnings.append(f"{key}: locator too short to re-check, add page, row or quote")
            continue
        if not isinstance(locator, dict):
            source["locator_issue"] = "missing source locator, add a page, figure, row or section"
        elif (directory / locator.get("file", source["file"])).resolve() != path.resolve():
            raise ValueError(f"{key}: locator.file differs from source file")
        else:
            quote = locator.get("quote")
            position = any(
                str(v).strip() for k, v in locator.items() if k not in {"file", "quote"} and v is not None
            )
            if not isinstance(quote, str) or not quote.strip():
                if position:
                    warnings.append(f"{key}: verify the specified position manually, no quote supplied")
                else:
                    source["locator_issue"] = "missing source locator, add a page, panel or quote"
            elif path.suffix.lower() in {".md", ".txt", ".csv", ".tsv"}:
                try:
                    text = path.read_text(encoding="utf-8-sig")
                except UnicodeDecodeError:
                    source["locator_issue"] = f"check encoding or verify quote manually in {path.name}"
                else:
                    source["locator_verified"] = " ".join(quote.split()) in " ".join(text.split())
                    if not source["locator_verified"]:
                        source["locator_issue"] = (
                            f"locator quote not found in {path.name}, check spelling and version"
                        )
            else:
                warnings.append(
                    f"{key}: verify quote and page manually in {path.name} or cite a text sidecar"
                )
        if source.get("locator_issue"):
            warnings.append(f"{key}: {source['locator_issue']}")
    return warnings


SHAPES = {
    "gene": "plain",
    "protein": "ellipse",
    "complex": "double",
    "family": "hexagon",
    "process": "diamond",
    "metabolite": "hexagon",
    "ion": "ellipse",
    "small molecule": "hexagon",
}


def entity_samples(nodes, lx, y):
    kinds = {}
    for n in nodes.values():
        kind = n.get("normalized_type") or n["entity_type"]
        kinds.setdefault((kind, n["shape"]), []).append(n)
    for i, ((kind, shape), members) in enumerate(kinds.items()):
        fills = {n.get("fill", "#F1F6FA") for n in members}
        yield dict(
            id=f"legend-ent-{i + 1}",
            label=kind,
            x=lx,
            y=y + i * 36,
            shape=shape,
            refs=list(dict.fromkeys(r for n in members for r in n["refs"])),
            node_ids=[n["id"] for n in members],
            fill=next(iter(fills)) if len(fills) == 1 else "white",
        )


def require_refs(item):
    if not item.get("refs") or item.get("decorative"):
        raise ValueError(f"{item['id']}: biological objects require evidence")


def compile_pathway(spec, directory, output):
    warnings = verify_sources(spec, directory)
    conflicts = expand_transport(spec)
    regions = {r["id"]: r for r in spec.get("regions", [])}
    nodes = {n["id"]: n for n in spec["nodes"]}
    for region in regions.values():
        require_refs(region)
    if len(nodes) != len(spec["nodes"]) or len(regions) != len(spec.get("regions", [])):
        raise ValueError("duplicate node or region ID")
    for e in spec["edges"]:
        if e["relation"] not in RELATIONS:
            raise ValueError(f"{e['id']}: unsupported relation {e['relation']}")
        if e["from"] not in nodes or e["to"] not in nodes:
            raise ValueError(f"{e['id']}: from and to must refer to declared nodes")
    warnings.extend(check(nodes, spec["edges"], regions, conflicts))
    warnings.extend(f"{item['id']}: {item['issue']}" for item in conflicts)
    if spec.get("entity_legend"):
        for n in nodes.values():
            n.setdefault("shape", SHAPES.get(n["normalized_type"], "rect"))
    mappings = encode(spec, directory)
    initial_view = spec.get("view")
    layout_report = None
    if spec.get("layout", "manual") == "auto":
        layout_report, issues = auto_layout(spec, RELATIONS)
        warnings.extend(issues)
    elif spec.get("layout", "manual") != "manual":
        raise ValueError("layout must be auto or manual")
    entities = {}
    for n in nodes.values():
        require_refs(n)
        if not n.get("entity_type") or not n.get("label"):
            raise ValueError(f"{n['id']}: supply a type and display label")
        if "membrane" in n:
            rx, ry, rw, rh = box(regions[n["membrane"]])
            x, y, w, h = box(n)
            crosses = (
                x < rx and x + w > rx + rw and ry <= y and y + h <= ry + rh
                if rw < rh
                else y < ry and y + h > ry + rh and rx <= x and x + w <= rx + rw
            )
            if not crosses:
                raise ValueError(f"{n['id']}: transmembrane node must span the membrane band")
        entities[n["id"]] = {
            k: n[k]
            for k in (
                "entity_type",
                "normalized_type",
                "label",
                "species",
                "canonical_id",
                "aliases",
                "state",
                "parent",
                "membrane",
                "refs",
                "members",
                "derived_from",
                "shape",
                "allowed_regions",
                "official_symbol",
            )
            if k in n
        }

    legend = spec["legend"]
    lx, ly = point(legend["at"])
    spacing = number(legend.get("row_height", 32))
    width, height = spec.get("view", [1000, 620])
    entries = {}
    semantic_edges = {}
    for edge in spec["edges"]:
        require_refs(edge)
        relation = edge["relation"]
        if relation not in RELATIONS:
            raise ValueError(f"{edge['id']}: unsupported relation {relation}")
        kind, default = RELATIONS[relation]
        status = edge.get("certainty", "reported")
        if status not in {"reported", "proposed"}:
            raise ValueError(f"{edge['id']}: unresolved claims belong in uncertainties")
        edge["kind"] = kind
        edge["dash"] = status == "proposed"
        edge["label"] = edge.get("label") or default
        key = relation, edge["label"], status, edge.get("line_width", 2)
        entries.setdefault(key, []).append(edge)
        semantic_edges[edge["id"]] = {"relation": relation, "certainty": status}
    legend_rows = []
    for i, ((relation, verb, status, weight), edges) in enumerate(entries.items()):
        y = ly + i * spacing
        if spacing < 18 or min(lx, y - 8) < 0 or lx + 65 >= width or y + 8 > height:
            raise ValueError("reserve more canvas space for the relationship legend")
        refs = list(dict.fromkeys(ref for e in edges for ref in e["refs"]))
        legend_rows.append(
            {
                "id": f"legend-rel-{i + 1}",
                "x": lx,
                "y": y,
                "kind": RELATIONS[relation][0],
                "dash": status == "proposed",
                "line_width": weight,
                "label": verb
                + (" " + legend.get("proposed_suffix", "(proposed)") if status == "proposed" else ""),
                "refs": refs,
            }
        )
    spec["relation_legend"] = legend_rows
    if spec.get("entity_legend"):
        samples = list(entity_samples(nodes, lx, ly + len(entries) * spacing + 12))
        spec["entity_samples"] = samples
        if samples:
            new_w = max(width, lx + 88 + max(extent(s["label"], 15)[0] for s in samples))
            new_h = max(height, samples[-1]["y"] + 28)
            if (new_w, new_h) != (width, height):
                spec["view"] = [new_w, new_h]
                if "height_mm" in spec:
                    spec["height_mm"] = spec.get("width_mm", 180) * new_h / new_w
                if layout_report:
                    layout_report.update(
                        canvas=spec["view"], body_pt=round(layout_report["body_pt"] * width / new_w, 2)
                    )
                if not layout_report:
                    warnings.append(
                        f"canvas expanded to {new_w:g}x{new_h:g} for entity legend, review print size"
                    )
    arrange_scales(spec, mappings)
    if layout_report:
        w, h = spec["view"]
        if "height_mm" in spec:
            spec["height_mm"] = spec.get("width_mm", 180) * h / w
        if initial_view and (w > initial_view[0] or h > initial_view[1]):
            warnings = [msg for msg in warnings if not msg.startswith("canvas expanded")]
            warnings.append(
                f"canvas expanded from {initial_view[0]:g}x{initial_view[1]:g} to {w:g}x{h:g} to keep the figure and legends inside the artboard"
            )
        layout_report["canvas"] = spec["view"]
        body = min(
            [*(n.get("size", 17) for n in nodes.values()), *(e.get("size", 13) for e in spec["edges"])]
            or [17]
        )
        layout_report["body_pt"] = round(body * spec.get("width_mm", 180) * 72 / (25.4 * w), 2)
        if layout_report["body_pt"] < spec.get("target_pt", 8) and not any(
            m.startswith("smallest label renders") for m in warnings
        ):
            warnings.append(
                f"body text is {layout_report['body_pt']} pt, check physical width and explicit sizes"
            )
    audit = build(spec, directory, output)
    if spec.get("entity_samples"):
        audit["entity_legend"] = spec["entity_samples"]
    audit.update(
        entities=entities,
        relationships=semantic_edges,
        legend=[
            dict(row, edge_ids=[e["id"] for e in edges])
            for row, edges in zip(legend_rows, entries.values())
        ],
    )
    if layout_report is not None:
        audit["layout"] = layout_report
    verify(output, mappings)
    audit["data_mapping"].extend(mappings)
    if conflicts:
        audit["conflicts"] = conflicts
    audit["warnings"].extend(warnings)
    return audit
