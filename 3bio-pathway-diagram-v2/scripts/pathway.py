"""Compile a source-bound pathway specification into figure primitives."""
from layout import auto_layout
from semantics import check
from visual_encoding import encode, verify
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
    "substrate": ("association", "consumed by"),
    "product": ("flow", "produces"),
    "catalyze": ("catalysis", "catalyzes"),
    "flow": ("flow", "flows to"),
    "reversible": ("reversible", "reversible"),
}


def verify_sources(spec, directory):
    for key, source in spec["sources"].items():
        path = directory / source["file"]
        if not path.is_file():
            raise ValueError(f"{key}: missing source {path}")
        actual = digest(path)
        if source.get("sha256", actual) != actual:
            raise ValueError(f"{key}: source version differs from declared hash")
        source["sha256"] = actual
        if not str(source.get("locator", "")).strip():
            raise ValueError(f"{key}: missing source locator")


def require_refs(item):
    if not item.get("refs") or item.get("decorative"):
        raise ValueError(f"{item['id']}: biological objects require evidence")


def compile_pathway(spec, directory, output):
    verify_sources(spec, directory)
    regions = {r["id"]: r for r in spec.get("regions", [])}
    nodes = {n["id"]: n for n in spec["nodes"]}
    for region in regions.values():
        require_refs(region)
    warnings = check(nodes, spec["edges"], regions)
    mappings = encode(spec, directory)
    layout_report = None
    if spec.get("layout","manual") == "auto":
        layout_report, issues = auto_layout(spec, RELATIONS)
        warnings.extend(issues)
    elif spec.get("layout","manual") != "manual":
        raise ValueError("layout must be auto or manual")
    entities = {}
    for n in nodes.values():
        require_refs(n)
        if not n.get("entity_type") or not n.get("label"):
            raise ValueError(f"{n['id']}: supply a type and display label")
        if "membrane" in n:
            rx, ry, rw, rh = box(regions[n["membrane"]])
            x, y, w, h = box(n)
            crosses = (x < rx and x+w > rx+rw and ry <= y and y+h <= ry+rh
                       if rw < rh else y < ry and y+h > ry+rh and rx <= x and x+w <= rx+rw)
            if not crosses:
                raise ValueError(f"{n['id']}: transmembrane node must span the membrane band")
        entities[n["id"]] = {k: n[k] for k in (
            "entity_type", "normalized_type", "label", "species", "canonical_id", "aliases", "state",
            "parent", "membrane", "refs", "members", "allowed_regions", "official_symbol") if k in n}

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
        if spacing < 18 or min(lx, y-8) < 0 or lx+65 >= width or y+8 > height:
            raise ValueError("reserve more canvas space for the relationship legend")
        refs = list(dict.fromkeys(ref for e in edges for ref in e["refs"]))
        legend_rows.append({"id": f"legend-rel-{i+1}", "x": lx, "y": y,
                            "kind": RELATIONS[relation][0], "dash": status == "proposed",
                            "line_width": weight, "label": verb + (
                                " " + legend.get("proposed_suffix", "(proposed)") if status == "proposed" else ""),
                            "refs": refs})
    spec["relation_legend"] = legend_rows
    audit = build(spec, directory, output)
    audit.update(entities=entities, relationships=semantic_edges,
                 legend=[dict(row, edge_ids=[e["id"] for e in edges])
                         for row, edges in zip(legend_rows, entries.values())])
    if layout_report is not None:
        audit["layout"] = layout_report
    verify(output, mappings)
    audit["data_mapping"].extend(mappings)
    audit["warnings"].extend(warnings)
    return audit
