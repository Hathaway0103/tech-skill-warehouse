"""Render source-bound Matplotlib figures with stable SVG object identifiers."""

from dataclasses import dataclass
from string import ascii_uppercase

import matplotlib as mpl
import numpy as np
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle
from matplotlib.transforms import Bbox, ScaledTranslation
from matplotlib.colors import Normalize

from sources import identifier, number


PALETTE = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#434953"]
MARKERS = ["o", "s", "^", "D", "v", "P", "X"]
LINESTYLES = ["-", "--", "-.", ":"]


@dataclass
class Point:
    row: int
    x: object
    y: object
    cells: list
    interval: tuple | None


def read_cell(source, record, column, cells, *, numeric=False):
    value, cell = source.cell(record, column, numeric)
    cells.append(cell)
    return str(value) if not numeric and value is not None else value


def scaled_cell(source, record, panel, role, cells):
    value = read_cell(source, record, panel[role], cells, numeric=True)
    if value is not None:
        value = number(value * number(panel.get(f"{role}_factor", 1), f"{role}_factor"), role)
    return value


def series_records(panel, source):
    grouping = panel.get("group")
    definitions = panel.get("series")
    if definitions is None:
        if grouping:
            raise ValueError("group requires an explicit ordered series list")
        definitions = [{"label": ""}]
    if not definitions or (not grouping and len(definitions) != 1):
        raise ValueError("provide one series without group, or an ordered series list with group")
    keys = [str(s["value"]) if grouping else "" for s in definitions]
    labels = [s.get("label", key) for key, s in zip(keys, definitions)]
    if len(set(keys)) != len(keys) or len(set(labels)) != len(labels):
        raise ValueError("series values and display labels must be unique")

    buckets = {key: [] for key in keys}
    omitted = []
    filters = panel.get("filters", {})
    for record in source.rows:
        cells = []
        if any(read_cell(source, record, key, cells) not in [str(v) for v in permitted]
               for key, permitted in filters.items()):
            omitted.append({"reason": "explicit filter", "row": record[0], "cells": cells})
            continue
        key = read_cell(source, record, grouping, cells) if grouping else ""
        if key not in buckets:
            raise ValueError(f"{source.key}:{record[0]}: unmapped series {key!r}")
        buckets[key].append((record, cells))
    return [(label, look, buckets[key]) for key, label, look in zip(keys, labels, definitions)], omitted


def error_interval(source, record, panel, y, cells):
    error = panel.get("error")
    if error is None or y is None:
        return None
    if not error.get("meaning"):
        raise ValueError("error bars require a source-supported meaning")
    mode = error["mode"]
    endpoints = {"delta": ("minus", "plus"), "bounds": ("low", "high")}[mode]
    factor = number(panel.get("y_factor", 1), "y_factor")
    if factor <= 0:
        raise ValueError("y_factor must be positive when showing intervals")
    low, high = [read_cell(source, record, error[field], cells, numeric=True) for field in endpoints]
    if low is None or high is None:
        return None
    if mode == "delta":
        if min(low, high) < 0:
            raise ValueError(f"{source.key}:{record[0]}: negative error magnitude")
        low, high = y - low * factor, y + high * factor
    else:
        low, high = low * factor, high * factor
    if not low <= y <= high:
        raise ValueError(f"{source.key}:{record[0]}: error interval does not contain its estimate")
    return number(low, "error lower bound"), number(high, "error upper bound")


def require_visible(panel, role, values):
    axis = panel.get(f"{role}_axis", {})
    for value in values:
        if value is None:
            continue
        if axis.get("scale") == "log" and value <= 0:
            raise ValueError(f"{role}_axis log scale requires positive values, got {value}")
        if "limits" in axis:
            lo, hi = sorted(axis["limits"])
            if not lo <= value <= hi:
                raise ValueError(f"{role}_axis limits exclude a plotted value: {value}")


def positional_chart(ax, panel, source, groups, index, warnings):
    kind, pid = panel["kind"], panel["id"]
    categorical = kind == "bar" or "categories" in panel
    values = []
    for label, look, records in groups:
        points = []
        for record, cells in records:
            x = (read_cell(source, record, panel["x"], cells) if categorical
                 else scaled_cell(source, record, panel, "x", cells))
            y = scaled_cell(source, record, panel, "y", cells)
            if panel.get("n"):
                n = read_cell(source, record, panel["n"], cells, numeric=True)
                if n is not None and (n < 0 or not n.is_integer()):
                    raise ValueError(f"{source.key}:{record[0]}: sample size must be a nonnegative integer")
            interval = error_interval(source, record, panel, y, cells)
            points.append(Point(record[0], x, y, cells, interval))
        if not points:
            raise ValueError(f"{pid}: series {label!r} has no rows")
        values.append((label, look, points))

    categories = list(panel.get("categories", []))
    if categorical and not categories:
        categories = list(dict.fromkeys(p.x for _, _, items in values for p in items if p.x is not None))
    if len(set(categories)) != len(categories):
        raise ValueError(f"{pid}: repeated category")
    positions = {label: i for i, label in enumerate(categories)}
    if categorical:
        unmapped = {p.x for _, _, items in values for p in items
                    if p.x is not None and p.x not in positions}
        if unmapped:
            raise ValueError(f"{pid}: categories omit {sorted(unmapped)}")
        ax.set_xticks(list(positions.values()), categories)
        ax.set_xlim(-0.5, len(categories) - 0.5)
    if kind == "bar":
        if panel.get("y_axis", {}).get("scale", "linear") != "linear":
            raise ValueError(f"{pid}: bar length requires a linear value axis")
        require_visible(panel, "y", [0])

    handles = []
    count = 0
    for order, (label, look, points) in enumerate(values):
        color = look.get("color", PALETTE[order % len(PALETTE)])
        marker = look.get("marker", MARKERS[order % len(MARKERS)])
        linestyle = look.get("linestyle", LINESTYLES[order % len(LINESTYLES)])
        width = panel.get("group_width", 0.80) / len(values)
        if kind == "bar" and not 0 < width <= 1 / len(values):
            raise ValueError(f"{pid}: group_width must be in (0, 1]")
        seen = set()
        x_draw, y_draw, bound_cells = [], [], []
        sample = None
        if kind == "line" and panel.get("order", "x") not in ("source", "x"):
            raise ValueError(f"{pid}: line order must be x or source")
        if kind == "line" and panel.get("order", "x") == "x":
            if any(p.x is None for p in points):
                raise ValueError(f"{pid}: a missing line x has unknown position; use order=source for a gap")
            points.sort(key=lambda p: positions[p.x] if categorical else p.x)
        for point in points:
            key = f"{pid}-s{order+1}-r{point.row}"
            bound_cells.extend(point.cells)
            if point.x is None or point.y is None:
                index.omitted.append({"panel": pid, "row": point.row, "reason": "missing x or y",
                                      "cells": point.cells})
                x_draw.append(np.nan)
                y_draw.append(np.nan)
                if kind == "bar" and point.x is not None:
                    center = positions[point.x] + (order - (len(values) - 1) / 2) * width
                    note = ax.annotate("†", (center, 0), xytext=(0, 3),
                                       textcoords="offset points", ha="center", color="#62666d")
                    index.bind(note, key+"-missing", "missing", {"x": point.x, "y": None}, point.cells)
                continue
            x = positions[point.x] if categorical else point.x
            require_visible(panel, "x", [x])
            require_visible(panel, "y", [point.y, *(point.interval or ())])
            axis = panel.get("y_axis", {})
            if "limits" not in axis and str(axis.get("unit", "")).lower() in {"%", "percent", "百分比"}:
                column = panel["y"]
                if not 0 <= point.y <= 100:
                    warnings.append(f"{source.key}:{point.row}:{column}: {point.y:g}% outside 0–100; check the unit")
            if kind == "bar":
                if x in seen:
                    raise ValueError(f"{pid}: more than one bar for {label!r}/{point.x!r}")
                seen.add(x)
                x += (order - (len(values) - 1) / 2) * width
                sample = ax.bar(x, point.y, width=width * 0.93, color=color,
                                edgecolor=look.get("edgecolor", color),
                                hatch=look.get("hatch"))[0]
                artist = sample
            else:
                if kind == "line" and x in seen:
                    warnings.append(f"{pid}: repeated line x={point.x!r} in {label!r}")
                seen.add(x)
                artist, = ax.plot(x, point.y, marker=marker, color=color,
                                  linestyle="none", zorder=3)
            index.bind(artist, key, kind, {"series": label, "x": point.x, "y": point.y,
                                          "x_draw": x, "interval": point.interval}, point.cells)
            x_draw.append(x)
            y_draw.append(point.y)
            count += 1
            if point.interval:
                low, high = point.interval
                bars = ax.errorbar(x, point.y, yerr=[[point.y - low], [high - point.y]],
                                   fmt="none", ecolor=look.get("error_color", "#242A30"),
                                   capsize=2.5, zorder=4)
                for part, component in enumerate([*bars.lines[1], *bars.lines[2]], 1):
                    index.bind(component, f"{key}-err-{part}", "error_bar",
                               {"of": key, "low": low, "high": high,
                                "meaning": panel["error"]["meaning"]}, point.cells)
            elif "error" in panel:
                warnings.append(f"{pid}: missing interval at {source.key}:{point.row}")
        if kind == "line":
            sample, = ax.plot(x_draw, y_draw, color=color, linestyle=linestyle, zorder=2)
            index.bind(sample, f"{pid}-s{order+1}-trace", "line_trace",
                       {"series": label, "x": [None if np.isnan(x) else x for x in x_draw],
                        "y": [None if np.isnan(y) else y for y in y_draw]}, bound_cells)
        magnitudes = [abs(p.y) for p in points if p.y not in (None, 0)]
        if len(magnitudes) > 1 and kind in {"line", "scatter", "bar"} and not panel.get("y_axis", {}).get("limits"):
            if max(magnitudes) / min(magnitudes) > 1000 and panel.get("y_axis", {}).get("scale") != "log":
                warnings.append(f"{pid}: {label or 'series'} spans >1000× in {source.key}:{panel['y']}; check unit or scale")
        if kind != "bar":
            sample = Line2D([], [], color=color, marker=marker,
                            linestyle=linestyle if kind == "line" else "none")
        if label:
            if sample is None:
                sample = Rectangle((0, 0), 1, 1, facecolor=color, hatch=look.get("hatch"))
            handles.append((sample, label))
    if not count:
        raise ValueError(f"{pid}: no valid x/y pairs")
    if kind == "bar" and any(p.x is not None and p.y is None for _, _, pts in values for p in pts):
        note = ax.text(1, 1.01, "† Missing value", transform=ax.transAxes, ha="right",
                       va="bottom", fontsize="small", color="#62666d")
        note.set_gid(f"{pid}-missing-key")
    return handles


def heatmap(ax, panel, source, groups, index, warnings):
    rows = []
    for record, cells in groups[0][2]:
        x = read_cell(source, record, panel["x"], cells)
        y = read_cell(source, record, panel["y"], cells)
        value = scaled_cell(source, record, panel, "value", cells)
        if x is None or y is None:
            raise ValueError(f"{source.key}:{record[0]}: missing heatmap cell coordinates")
        rows.append((x, y, value, cells))
    x_order = panel.get("categories", list(dict.fromkeys(r[0] for r in rows)))
    y_order = panel.get("row_categories", list(dict.fromkeys(r[1] for r in rows)))
    if not x_order or not y_order or len(set(x_order)) != len(x_order) or len(set(y_order)) != len(y_order):
        raise ValueError("heatmap row and column orders must be nonempty and unique")
    data = [v for _, _, v, _ in rows if v is not None]
    if not data:
        raise ValueError("heatmap requires at least one finite value")
    lo, hi = panel.get("value_limits", [min(data), max(data)])
    if lo > min(data) or hi < max(data):
        raise ValueError("value_limits exclude a heatmap value")
    if lo == hi:
        delta = abs(lo) * 0.05 or 0.5
        lo, hi = lo - delta, hi + delta
    cmap = mpl.colormaps[panel.get("cmap", "viridis")]
    norm = Normalize(lo, hi)
    seen = set()
    for x, y, value, cells in rows:
        if (x, y) in seen:
            raise ValueError(f"repeated heatmap cell {x!r}/{y!r}")
        seen.add((x, y))
        i, j = x_order.index(x), y_order.index(y)
        rect = Rectangle((i - 0.5, j - 0.5), 1, 1,
                         fc=cmap(norm(value)) if value is not None else "#eceef2",
                         ec="white", lw=.5, hatch="//" if value is None else None)
        ax.add_patch(rect)
        index.bind(rect, f"{panel['id']}-c{i+1}-r{j+1}", "heatmap_cell",
                   {"x": x, "y": y, "value": value}, cells)
    missing = len(x_order) * len(y_order) - len(seen)
    empty = sum(v is None for _, _, v, _ in rows)
    if missing or empty:
        warnings.append(f"{panel['id']}: {missing} absent cells are blank, {empty} missing values are hatched")
    ax.set(xticks=range(len(x_order)), yticks=range(len(y_order)),
           xlim=(-.5, len(x_order) - .5), ylim=(len(y_order) - .5, -.5))
    ax.set_xticklabels(x_order)
    ax.set_yticklabels(y_order)
    legend = ax.figure.colorbar(mpl.cm.ScalarMappable(norm=norm, cmap=cmap), ax=ax)
    legend.solids.set_rasterized(False)
    legend.set_label(panel["value_label"])
    return []


def summary_box(ax, panel, source, groups, index, warnings):
    fields = ["whislo", "q1", "med", "q3", "whishi"]
    boxes, entries = [], []
    for record, cells in groups[0][2]:
        label = read_cell(source, record, panel["x"], cells)
        stats = {field: read_cell(source, record, panel["statistics"][field], cells, numeric=True)
                 for field in fields}
        if label is None or any(value is None for value in stats.values()):
            raise ValueError(f"{source.key}:{record[0]}: incomplete box summary")
        ordered = list(stats.values())
        if ordered != sorted(ordered):
            raise ValueError(f"{source.key}:{record[0]}: invalid box summary order")
        require_visible(panel, "y", ordered)
        boxes.append({"label": label, "fliers": [], **stats})
        entries.append((record[0], cells))
    if not boxes or len({b["label"] for b in boxes}) != len(boxes):
        raise ValueError("box requires distinct labels and at least one source summary")
    if not panel.get("box_meaning"):
        raise ValueError("specify the reported box and whisker convention")
    artists = ax.bxp(boxes, showfliers=False, patch_artist=True,
                    boxprops={"facecolor": "#deedf7", "edgecolor": PALETTE[0]},
                    medianprops={"color": PALETTE[1]})
    for name, objects in artists.items():
        for i, artist in enumerate(objects):
            box_index = i // 2 if name in ("whiskers", "caps") else i
            row, cells = entries[box_index]
            values = {**boxes[box_index], "meaning": panel["box_meaning"]}
            index.bind(artist, f"{panel['id']}-r{row}-{name}-{i+1}", "box_" + name, values, cells)
    return []


def pie(ax, panel, source, groups, index, warnings):
    values, labels, entries = [], [], []
    for record, cells in groups[0][2]:
        label = read_cell(source, record, panel["x"], cells)
        value = scaled_cell(source, record, panel, "y", cells)
        if label is None or value is None or value < 0:
            raise ValueError(f"{source.key}:{record[0]}: invalid pie label or value")
        labels.append(label)
        values.append(value)
        entries.append((record[0], cells))
    total = number(sum(values), "pie total")
    if total <= 0 or len(set(labels)) != len(labels):
        raise ValueError("pie requires distinct labels and a positive total")
    colors = panel.get("colors", PALETTE)
    if len(colors) < len(labels):
        raise ValueError("provide a distinct color for each slice")
    fractions = [v / total for v in values]
    wedges, _ = ax.pie(fractions, colors=colors,
                       startangle=panel.get("startangle", 90), counterclock=False,
                       wedgeprops={"edgecolor": "white", "linewidth": 0.8})
    handles = []
    for wedge, fraction, value, label, (row, cells) in zip(wedges, fractions, values, labels, entries):
        index.bind(wedge, f"{panel['id']}-r{row}", "pie_slice",
                   {"category": label, "value": value, "fraction": fraction, "total": total}, cells)
        handles.append((wedge, label))
    return handles


def axis_options(ax, panel, tracked):
    for role, axis_obj in (("x", ax.xaxis), ("y", ax.yaxis)):
        settings = panel.get(f"{role}_axis", {})
        if settings.get("scale"):
            getattr(ax, f"set_{role}scale")(settings["scale"])
        if "label" in settings:
            label = settings["label"]
            if settings.get("unit"):
                label += f" ({settings['unit']})"
            getattr(ax, f"set_{role}label")(label)
            axis_obj.label.set_gid(f"{panel['id']}-{role}-label")
        if "ticks" in settings:
            getattr(ax, f"set_{role}ticks")(settings["ticks"], settings.get("tick_labels"))
        if "limits" in settings:
            lo, hi = settings["limits"]
            if lo == hi:
                raise ValueError(f"{role}_axis limits must have nonzero width")
            getattr(ax, f"set_{role}lim")(lo, hi)
        axis_obj.set_tick_params(labelrotation=settings.get("rotation", 0))
    tracked.extend([ax.xaxis.label, ax.yaxis.label, ax.xaxis.offsetText, ax.yaxis.offsetText])
    if panel.get("title"):
        title = ax.set_title(panel["title"], loc="left", fontweight="bold")
        title.set_gid(f"{panel['id']}-title")
        tracked.append(title)


def annotate(ax, panel, index, tracked):
    for note in panel.get("annotations", []):
        if not note.get("source"):
            raise ValueError("annotations require a source locator or explicit edit instruction")
        gid = f"{panel['id']}-note-{identifier(note['id'])}"
        if "bracket" in note:
            x1, x2, y, h = note["bracket"]
            require_visible(panel, "x", [x1, x2])
            require_visible(panel, "y", [y, y-h])
            bracket, = ax.plot([x1, x1, x2, x2], [y-h, y, y, y-h],
                               color="#242A30", linewidth=.8)
            index.bind(bracket, gid+"-bracket", "bracket", note["bracket"],
                       citation=note["source"])
            xy = ((x1 + x2) / 2, y)
            align = "center"
        else:
            xy, align = note["xy"], note.get("align", "left")
            if note.get("coords", "data") == "data":
                require_visible(panel, "x", [xy[0]])
                require_visible(panel, "y", [xy[1]])
        label = ax.annotate(note["text"], xy, xycoords=note.get("coords", "data"),
                            xytext=note.get("offset_pt", [0, 3]), textcoords="offset points",
                            ha=align, va="bottom", annotation_clip=False)
        index.bind(label, gid, "annotation", {"text": note["text"], "xy": xy},
                   citation=note["source"])
        tracked.append(label)


def draw(figure, spec, sources, index, warnings):
    shapes = {"line": positional_chart, "bar": positional_chart, "scatter": positional_chart,
              "heatmap": heatmap, "box": summary_box, "pie": pie}
    panels = spec["panels"]
    if not panels:
        raise ValueError("spec must have at least one panel")
    columns = spec.get("columns", min(2, len(panels)))
    rows = (len(panels) + columns - 1) // columns
    grid = figure.add_gridspec(rows, columns)
    groups_for_layout = []
    panel_ids = set()
    for order, panel in enumerate(panels):
        key = identifier(panel["id"])
        index.panel_id = key
        if key in panel_ids:
            raise ValueError(f"duplicate panel: {key}")
        panel_ids.add(key)
        kind = panel["kind"]
        source = sources[panel["source"]]
        groups, omitted = series_records(panel, source)
        index.omitted.extend({"panel": key, **row} for row in omitted)
        if kind in ("heatmap", "box", "pie") and len(groups) != 1:
            raise ValueError(f"{kind} accepts one series per panel")
        ax = figure.add_subplot(grid[order // columns, order % columns])
        ax.set_gid(key)
        ax.spines[["right", "top"]].set_visible(False)
        if panel.get("grid", kind not in ("heatmap", "pie")):
            ax.set_axisbelow(True)
            ax.grid(axis="y", color="#e1e5eb", linewidth=.5)
        handles = shapes[kind](ax, panel, source, groups, index, warnings)
        own_labels = []
        axis_options(ax, panel, own_labels)
        annotate(ax, panel, index, own_labels)
        if len(panels) > 1 or "letter" in panel:
            natural = ascii_uppercase[order] if order < len(ascii_uppercase) else str(order+1)
            letter = ax.text(0, 1, panel.get("letter", natural),
                             transform=ax.transAxes + ScaledTranslation(-8/72, 4/72, figure.dpi_scale_trans),
                             fontsize=mpl.rcParams["font.size"] + 2, fontweight="bold",
                             ha="right", va="bottom", clip_on=False)
            letter.set_gid(f"{key}-panel-letter")
            own_labels.append(letter)
        legend = panel.get("legend", {})
        if handles and legend.get("show", True):
            artists, labels = zip(*handles)
            box = ax.legend(artists, labels, loc=legend.get("loc", "best"),
                            ncols=legend.get("columns", 1), frameon=legend.get("frame", False))
            box.set_gid(f"{key}-legend")
            for i, item in enumerate(box.get_texts(), 1):
                item.set_gid(f"{key}-legend-label-{i}")
            own_labels.extend(box.get_texts())
        groups_for_layout.append((ax, own_labels))
    title = None
    if spec.get("title"):
        title = figure.suptitle(spec["title"])
    return groups_for_layout, title


def visible_tick_labels(ax):
    if not ax.axison:
        return []
    labels = []
    for axis in (ax.xaxis, ax.yaxis):
        if not axis.get_visible():
            continue
        low, high = sorted(axis.get_view_interval())
        for tick in [*axis.get_major_ticks(), *axis.get_minor_ticks()]:
            location = tick.get_loc()
            if low <= location <= high or np.isclose(location, [low, high], rtol=1e-12, atol=0).any():
                labels.extend((tick.label1, tick.label2))
    return labels


def layout_checks(figure, axes_groups, title, warnings):
    renderer = figure.canvas.get_renderer()
    frame = figure.bbox.padded(1)
    groups = [[*labels, *visible_tick_labels(ax)] for ax, labels in axes_groups]
    labels = [label for group in groups for label in group]
    if title is not None:
        labels.append(title)
    boxes = {}
    for artist in labels:
        if artist.get_visible() and artist.get_text():
            box = artist.get_window_extent(renderer)
            boxes[artist] = box
            if not frame.contains(box.x0, box.y0) or not frame.contains(box.x1, box.y1):
                warnings.append(f"text outside figure: {artist.get_text()!r}")
    for group in groups:
        for i, first in enumerate(group):
            if first not in boxes:
                continue
            for second in [*group[i+1:], title]:
                if second not in boxes:
                    continue
                common = Bbox.intersection(boxes[first], boxes[second])
                if common and common.width > 2 and common.height > 2:
                    warnings.append(f"possible text overlap: {first.get_text()!r} / {second.get_text()!r}")
