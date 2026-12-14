"""Measure drawn artists against the source rows before writing the exports."""

import math
from collections import defaultdict


RELATIVE = 1e-9
ABSOLUTE = 1e-8


def raw_value(cells, column, source, numeric=False, factor=1):
    raw = cells[column]
    value = str(raw).strip() if raw is not None else ""
    if not value or value in {str(token) for token in source.options.get("missing", [])}:
        return None
    return float(value.replace("−", "-")) * float(factor) if numeric else value


def readback(index, panels, sources):
    panels = {panel["id"]: panel for panel in panels}
    groups = defaultdict(list)
    for key, mark in index.marks.items():
        groups[(index.panel_ids[key], mark["kind"])].append((key, mark))
    checked = skipped = mismatched = 0
    differences, samples = [], {}

    def compare(key, measured, expected, mark, tolerance=ABSOLUTE):
        nonlocal checked, mismatched
        measured = [None if value is None else float(value) for value in measured]
        expected = [None if value is None else float(value) for value in expected]
        checked += 1
        equal = len(measured) == len(expected) and all(
            a is b if a is None or b is None else math.isclose(a, b, rel_tol=RELATIVE, abs_tol=tolerance)
            for a, b in zip(measured, expected))
        if not equal:
            mismatched += 1
            if len(differences) < 30:
                differences.append({"mark_id": key, "expected": expected[:12], "measured": measured[:12],
                                    "source_cells": mark["cells"][:5], "measurements": len(expected)})
        elif len(samples) < 12:
            samples[key] = {"expected": expected[:12], "measured": measured[:12]}

    def cell_rows(cells):
        rows = {}
        for cell in cells:
            rows.setdefault(cell["row"], {})[cell["column"]] = cell["raw"]
        return rows

    def finite(value):
        return float(value) if math.isfinite(value) else None

    def line_xy(artist):
        coords = artist.axes.transData.inverted().transform(
            artist.get_transform().transform(artist.get_xydata()))
        return [(finite(x), finite(y)) for x, y in coords]

    for (pid, kind), entries in groups.items():
        panel = panels[pid]
        source = sources[panel["source"]]
        pie_total = None
        color_scale = None
        if kind in {"bar", "scatter", "line", "line_trace", "heatmap_cell"}:
            axis = index.artists[entries[0][0]].axes
            categories = dict(zip((label.get_text() for label in axis.get_xticklabels()), axis.get_xticks()))
            row_categories = dict(zip((label.get_text() for label in axis.get_yticklabels()), axis.get_yticks()))
        if kind == "heatmap_cell":
            from matplotlib.colors import Normalize

            values = [raw_value(cell_rows(mark["cells"])[mark["cells"][0]["row"]],
                                panel["value"], source, True, panel.get("value_factor", 1)) for _, mark in entries]
            observed = [value for value in values if value is not None]
            low, high = panel.get("value_limits", (min(observed), max(observed)))
            if low == high:
                pad = abs(low) * .05 or .5
                low, high = low - pad, high + pad
            color_scale = Normalize(low, high)
        if kind == "pie_slice":
            pie_total = sum(raw_value(cell_rows(mark["cells"])[mark["cells"][0]["row"]],
                                      panel["y"], source, True, panel.get("y_factor", 1))
                            for _, mark in entries)
        for key, mark in entries:
            artist = index.artists[key]
            values = mark["values"]
            if kind not in {"bar", "scatter", "line", "line_trace", "heatmap_cell", "pie_slice",
                            "error_bar", "box_boxes", "box_medians", "box_caps", "box_whiskers"}:
                skipped += 1
                continue
            rows = cell_rows(mark["cells"])
            cells = next(iter(rows.values()))
            if kind in {"bar", "scatter", "line", "line_trace"}:
                categorical = kind == "bar" or "categories" in panel
                expected = []
                for record in rows.values():
                    x = raw_value(record, panel["x"], source, not categorical, panel.get("x_factor", 1))
                    y = raw_value(record, panel["y"], source, True, panel.get("y_factor", 1))
                    if x is None or y is None:
                        expected.extend((None, None))
                        continue
                    if categorical:
                        x = categories.get(x)
                    if kind == "bar" and x is not None:
                        order = int(key[len(pid)+2:].split("-", 1)[0])
                        n = len(panel.get("series", [None]))
                        x += (order - 1 - (n - 1) / 2) * panel.get("group_width", .80) / n
                    expected.extend((x, y))
                if kind == "bar":
                    measured = [artist.get_x() + artist.get_width()/2, artist.get_y() + artist.get_height()]
                else:
                    # A gap is stored as a pair of NaNs. Preserve that gap through log transforms.
                    measured = [v for xy in line_xy(artist) for v in (xy if None not in xy else (None, None))]
                compare(key, measured, expected, mark)
            elif kind == "error_bar":
                error = panel["error"]
                factor = panel.get("y_factor", 1)
                y = raw_value(cells, panel["y"], source, True, factor)
                if error["mode"] == "delta":
                    low = y - raw_value(cells, error["minus"], source, True, factor)
                    high = y + raw_value(cells, error["plus"], source, True, factor)
                else:
                    low = raw_value(cells, error["low"], source, True, factor)
                    high = raw_value(cells, error["high"], source, True, factor)
                if hasattr(artist, "get_segments"):
                    measured = [float(p[1]) for p in artist.get_segments()[0]]
                    expected = [low, high]
                else:
                    measured = [pair[1] for pair in line_xy(artist)]
                    expected = [low if key.endswith("-1") else high]
                compare(key, measured, expected, mark)
            elif kind == "heatmap_cell":
                x = raw_value(cells, panel["x"], source)
                y = raw_value(cells, panel["y"], source)
                expected = [categories.get(x), row_categories.get(y), 1, 1]
                measured = [artist.get_x() + .5, artist.get_y() + .5, artist.get_width(), artist.get_height()]
                compare(key, measured, expected, mark)
                value = raw_value(cells, panel["value"], source, True, panel.get("value_factor", 1))
                if value is not None:
                    from matplotlib import colormaps
                    expected_color = colormaps[panel.get("cmap", "viridis")](color_scale(value))
                    compare(key + ":fill", list(artist.get_facecolor()), list(expected_color), mark)
            elif kind == "pie_slice":
                value = raw_value(cells, panel["y"], source, True, panel.get("y_factor", 1))
                compare(key, [abs(artist.theta2 - artist.theta1) / 360], [value / pie_total],
                        mark, tolerance=2e-7)
            else:
                stats = {name: raw_value(cells, column, source, True)
                         for name, column in panel["statistics"].items()}
                if kind == "box_boxes":
                    verts = artist.get_path().vertices
                    y = artist.axes.transData.inverted().transform(artist.get_transform().transform(verts))[:, 1]
                    measured, expected = [float(min(y)), float(max(y))], [stats["q1"], stats["q3"]]
                elif kind == "box_medians":
                    measured = sorted({float(value) for value in artist.get_ydata()})
                    expected = [stats["med"]]
                else:
                    side = int(key.rsplit("-", 1)[-1]) % 2
                    end = stats["whislo" if side else "whishi"]
                    measured = [float(value) for value in artist.get_ydata()]
                    expected = ([end, end] if kind == "box_caps" else
                                [stats["q1" if side else "q3"], end])
                compare(key, measured, expected, mark)
    return {"mode": "geometry_readback", "checked": checked, "mismatched": mismatched, "skipped": skipped,
            "tolerance": {"relative": RELATIVE, "absolute": ABSOLUTE, "pie_fraction": 2e-7},
            "mismatches": differences, "samples": samples}
