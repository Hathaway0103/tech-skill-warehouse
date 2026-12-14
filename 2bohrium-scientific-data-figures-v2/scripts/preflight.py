"""Collect source and panel specification errors before invoking the renderer."""

from sources import Source, identifier


KINDS = ("line", "scatter", "bar", "heatmap", "box", "pie")
TOP = {"version", "size_mm", "columns", "title", "style", "export", "sources", "panels"}


def preflight(spec, base):
    if not isinstance(spec, dict):
        raise ValueError("specification must be an object")
    problems = []
    if spec.get("version") != 1:
        problems.append("$.version: expected 1")
    problems.extend(f"$: unknown top-level key {key!r}; expected one of {sorted(TOP)}"
                    for key in sorted(spec.keys() - TOP))
    sources = {}
    options_by_key = spec.get("sources")
    if not isinstance(options_by_key, dict) or not options_by_key:
        problems.append("$.sources: expected a nonempty object")
        options_by_key = {}
    for key, options in options_by_key.items():
        try:
            sources[key] = Source(identifier(key), options, base)
        except (ValueError, OSError, ImportError, KeyError, TypeError) as exc:
            problems.append(f"$.sources.{key}: {exc}")
    panels = spec.get("panels")
    if not isinstance(panels, list) or not panels:
        return sources, [], [*problems, "$.panels: expected a nonempty list"]
    ids, valid = set(), []
    for i, panel in enumerate(panels):
        path = f"$.panels[{i}]"
        if not isinstance(panel, dict):
            problems.append(f"{path}: expected an object")
            continue
        start = len(problems)
        key = panel.get("id")
        try:
            identifier(key)
            if key in ids:
                raise ValueError(f"duplicate panel id {key!r}")
            ids.add(key)
        except ValueError as exc:
            problems.append(f"{path}.id: {exc}")
        kind = panel.get("kind")
        if kind not in KINDS:
            problems.append(f"{path}.kind: unknown panel kind {kind!r}; expected one of {'/'.join(KINDS)}")
            continue
        source_key = panel.get("source")
        source = sources.get(source_key) if isinstance(source_key, str) else None
        if source is None:
            problems.append(f"{path}.source: unavailable source {source_key!r}; declared: {list(options_by_key)}")
            continue

        roles = [("x", panel.get("x"), kind in {"line", "scatter"} and "categories" not in panel)]
        if kind == "heatmap":
            roles.extend([("y", panel.get("y"), False), ("value", panel.get("value"), True)])
        elif kind == "box":
            stats = panel.get("statistics", {})
            roles.extend((f"statistics.{key}", stats.get(key) if isinstance(stats, dict) else None, True)
                         for key in ("whislo", "q1", "med", "q3", "whishi"))
        else:
            roles.append(("y", panel.get("y"), True))
        for role in ("group", "n"):
            if role in panel:
                roles.append((role, panel[role], role == "n"))
        error = panel.get("error")
        if error is not None:
            mode = error.get("mode") if isinstance(error, dict) else None
            if mode not in ("bounds", "delta"):
                problems.append(f"{path}.error.mode: expected bounds or delta")
            else:
                roles.extend((f"error.{key}", error.get(key), True)
                             for key in (("low", "high") if mode == "bounds" else ("minus", "plus")))
        filters = panel.get("filters", {})
        if not isinstance(filters, dict) or any(not isinstance(values, list) for values in filters.values()):
            problems.append(f"{path}.filters: expected source columns mapped to lists")
            filters = {}
        numeric_columns = {}
        for role, column, numeric in [*roles, *((f"filters.{key}", key, False) for key in filters)]:
            if not isinstance(column, str) or column not in source.columns:
                problems.append(f"{path}.{role}: unknown column {column!r}; available: {list(source.columns)}")
            elif numeric:
                numeric_columns.setdefault(column, role)
        group = panel.get("group")
        series = panel.get("series", [])
        keys = {str(series_row["value"]) for series_row in series
                if isinstance(series_row, dict) and "value" in series_row} if isinstance(series, list) else set()
        unknown = set()
        filter_sets = {field: {str(value) for value in accepted} for field, accepted in filters.items()}

        def excluded(record, field, allowed):
            value, _ = source.cell(record, field)
            return value is None or str(value) not in allowed

        for record in source.rows:
            try:
                if any(excluded(record, field, allowed) for field, allowed in filter_sets.items()
                       if field in source.columns):
                    continue
                if isinstance(group, str) and group in source.columns:
                    value, _ = source.cell(record, group)
                    if str(value) not in keys and str(value) not in unknown:
                        unknown.add(str(value))
                        problems.append(f"{path}.series: {source.key}:{record[0]}:{group} has unmapped "
                                        f"value {value!r}; declared: {sorted(keys)}")
                for column, role in numeric_columns.items():
                    try:
                        source.cell(record, column, numeric=True)
                    except ValueError as exc:
                        problems.append(f"{path}.{role}: {exc}")
            except ValueError as exc:
                problems.append(f"{path}: {exc}")
            if len(problems) - start >= 50:
                problems.append(f"{path}: stopped after 50 diagnostics; fix these and rerun")
                break
        if start == len(problems):
            valid.append(panel)
    return sources, valid, problems
