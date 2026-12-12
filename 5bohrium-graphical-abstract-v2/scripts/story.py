"""Bind abstract statements to visible SVG labels, supporting objects and source files."""

from figure_io import digest


def stamp_sources(spec, directory, destinations):
    blocked = {path.resolve() for path in destinations}
    hashes = {}
    for key, source in spec["sources"].items():
        path = (directory / source["file"]).resolve()
        if path in blocked:
            raise ValueError(f"{key}: output path would overwrite an input")
        if path not in hashes:
            hashes[path] = digest(path)
        if source.get("sha256", hashes[path]) != hashes[path]:
            raise ValueError(f"{key}: source hash differs from the recorded version")
        source["sha256"] = hashes[path]
    for chart in spec.get("charts", []):
        data_path = (directory / chart["file"]).resolve()
        if data_path in blocked:
            raise ValueError(f"{chart['id']}: output path would overwrite the data table")
        declared = {(directory / spec["sources"][key]["file"]).resolve() for key in chart["refs"]}
        if data_path not in declared:
            raise ValueError(f"{chart['id']}: include the plotted table in the chart's source refs")


def prepare_story(spec):
    roles = ("question", "method", "result", "conclusion")
    story = spec["story"]
    if set(story) != set(roles):
        raise ValueError("story requires question, method, result and conclusion")
    objects = {item["id"]: item for group in ("nodes", "regions", "geometry", "charts", "edges", "labels")
               for item in spec.get(group, [])}
    width, height = spec.get("view", (1000, 620))
    defaults = ((.045, .13, .031), (.045, .27, .021), (.52, .27, .021), (.045, .91, .025))
    labels = spec.setdefault("labels", [])
    mapping = {}
    for role, (x, y, size) in zip(roles, defaults):
        part = story[role]
        if not part.get("label", "").strip() or not part.get("refs"):
            raise ValueError(f"{role}: a visible statement and source refs are required")
        support = part.get("objects", [])
        if not isinstance(support, list) or any(obj not in objects or objects[obj].get("decorative") for obj in support):
            raise ValueError(f"{role}: objects must identify scientific elements in this figure")
        label = {"x": x * width, "y": y * height, "size": round(size * width), "bold": True,
                 **{k: v for k, v in part.items() if k in ("x", "y", "size", "bold", "fill", "anchor", "label", "refs")},
                 "id": "story-" + role}
        labels.append(label)
        mapping[role] = {"statement": label["label"], "svg_id": label["id"], "objects": support, "refs": label["refs"]}
    return mapping
