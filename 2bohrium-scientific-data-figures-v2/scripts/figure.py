"""Command-line entry point for a source-bound scientific figure workflow."""

import argparse
import copy
import json
import os
import shutil
import subprocess
import sys
import re
import warnings as python_warnings
from pathlib import Path

from artifacts import edit_svg, inspect_svg, read_svg, render_svg, report_exports, semantic_digest, svg_objects, svg_page_mm
from contract import atomic_json, check_result, init_result, link_audit
from preflight import TOP, preflight
from sources import Index, load_json, number, sha256, write_json


VERSION = "1.1.0"
STYLE_KEYS = {"font_family", "font_size", "line_width", "marker_size", "background",
              "spine_width", "label_size", "tick_size", "legend_size", "pad_mm", "preset"}
PANEL_STYLE = {"legend", "grid", "letter"}
SERIES_STYLE = {"color", "marker", "linestyle", "hatch", "edgecolor", "error_color"}
EXPORT_KEYS = {"dpi", "transparent", "tiff", "preset"}
CJK_FAMILIES = ("Noto Sans CJK JP", "Noto Sans CJK SC", "Noto Sans SC", "Source Han Sans SC",
                "Source Han Sans CN", "Microsoft YaHei", "PingFang SC", "SimHei",
                "WenQuanYi Zen Hei")


def new_directory(destination, operation):
    requested = destination.resolve()
    requested.parent.mkdir(parents=True, exist_ok=True)
    for version in range(1, 10001):
        destination = requested if version == 1 else requested.with_name(f"{requested.name}_v{version}")
        try:
            destination.mkdir()
        except FileExistsError:
            continue
        break
    else:
        raise ValueError(f"no free output directory based on {requested}")
    if destination != requested:
        print(f"Output already exists; using {destination}", file=sys.stderr)
    try:
        report = operation(destination)
    except Exception as exc:
        warnings = [f"{type(exc).__name__}: {exc}"]
        exports = report_exports(destination, warnings)
        report = {"status": "partial" if exports else "blocked", "reason": warnings[0],
                  "warnings": warnings, "exports": exports}
        print(f"figure: {warnings[0]}", file=sys.stderr)
    atomic_json(destination / "figure.audit.json", {"tool_version": VERSION, **report})
    print(destination)
    return destination, report["status"]


def relativize(path, directory):
    try:
        return Path(os.path.relpath(path, directory)).as_posix()
    except ValueError:  # Windows can place source and destination on different drives.
        return path.as_posix()


def save_spec(stage, destination, spec, sources, bundle_data):
    snapshot = copy.deepcopy(spec)
    for key, source in sources.items():
        entry = snapshot["sources"][key]
        entry["origin"] = entry.get("origin") or source.options["path"]
        entry["sha256"] = source.hash
        if bundle_data:
            name = f"data/{key}{source.path.suffix.lower()}"
            target = stage / name
            target.parent.mkdir(exist_ok=True)
            shutil.copyfile(source.path, target)
            if sha256(target) != source.hash:
                raise ValueError(f"{key}: source changed during bundling")
            entry["path"] = name
        else:
            entry["path"] = relativize(source.path, destination)
    write_json(stage / "figure.spec.json", snapshot)
    return snapshot


def font_setup(style):
    from matplotlib import font_manager

    families = style.get("font_family", ["DejaVu Sans"])
    if not isinstance(families, list) or not families:
        raise ValueError("style.font_family must list installed font families in preference order")
    available, notes = [], []
    requested = list(dict.fromkeys([*families, "DejaVu Sans"]))
    installed = {font.name for font in font_manager.fontManager.ttflist}
    fallback = next((family for family in CJK_FAMILIES if family in installed), None)
    if fallback and fallback not in requested:
        requested.append(fallback)
    for family in requested:
        try:
            font = font_manager.findfont(font_manager.FontProperties(family=[family]),
                                         fallback_to_default=False)
        except ValueError:
            notes.append(f"font unavailable: {family}")
        else:
            available.append({"family": family, "file": Path(font).name, "sha256": sha256(font)})
    rc = {"font.family": [font["family"] for font in available],
          "font.size": style.get("font_size", 9),
          "axes.labelsize": style.get("label_size", style.get("font_size", 9)),
          "xtick.labelsize": style.get("tick_size", style.get("font_size", 9)),
          "ytick.labelsize": style.get("tick_size", style.get("font_size", 9)),
          "legend.fontsize": style.get("legend_size", style.get("font_size", 9)),
          "lines.linewidth": style.get("line_width", 1.3),
          "lines.markersize": style.get("marker_size", 4.6),
          "axes.linewidth": style.get("spine_width", .75),
          "axes.facecolor": style.get("background", "white"),
          "figure.facecolor": style.get("background", "white"),
          "svg.fonttype": "none", "svg.hashsalt": "bohrium-scientific-data-figures",
          "pdf.fonttype": 42, "pdf.use14corefonts": False, "text.usetex": False,
          "text.parse_math": False, "axes.formatter.use_locale": False,
          "axes.formatter.useoffset": False,
          "axes.formatter.limits": (-4, 5), "path.simplify": False}
    return rc, available, notes


def export_settings(options):
    invalid = options.keys() - EXPORT_KEYS
    if invalid:
        raise ValueError(f"unrecognized export settings: {sorted(invalid)}")
    dpi = options.get("dpi", 300)
    if isinstance(dpi, bool) or not isinstance(dpi, int) or not 36 <= dpi <= 2400:
        raise ValueError("export.dpi must be an integer from 36 to 2400")
    return dpi, options.get("transparent", False)


def emit_tiff(directory, dpi):
    from PIL import Image

    pending = directory / ".figure.tiff"
    try:
        with Image.open(directory / "figure.png") as image:
            image.save(pending, format="TIFF", dpi=(dpi, dpi), compression="raw")
        pending.replace(directory / "figure.tiff")
    finally:
        pending.unlink(missing_ok=True)


def expand_presets(spec):
    references = Path(__file__).resolve().parents[1] / "references"
    effective = copy.deepcopy(spec)
    receipts = {}
    for section in ("style", "export"):
        settings = effective.setdefault(section, {})
        name = settings.pop("preset", None)
        if name is None:
            continue
        presets = load_json(references / f"{section}_presets.json")
        if name not in presets:
            raise ValueError(f"$.{section}.preset: unknown {name!r}; available: {sorted(presets)}")
        preset = presets[name]
        for key in ("size_mm", "columns"):
            if key in preset:
                effective.setdefault(key, preset[key])
        effective[section] = {**preset[section], **settings}
        receipts[section] = {"name": name, "expanded": effective[section]}
    return effective, receipts


def compact_audit(directory, data):
    marks, reverse, omitted = (data[key] for key in ("marks", "by_source_cell", "omitted_records"))
    if len(marks) <= 2000 and len(json.dumps(data, ensure_ascii=False).encode("utf-8")) < 500_000:
        return data
    with (directory / "figure.marks.jsonl").open("w", encoding="utf-8") as stream:
        for key, row in marks.items():
            stream.write(json.dumps({"id": key, **row}, ensure_ascii=False, allow_nan=False,
                                    separators=(",", ":")) + "\n")
        for row in omitted:
            stream.write(json.dumps({"omitted_record": row}, ensure_ascii=False, separators=(",", ":")) + "\n")
    mark_sample = {key: value for key, value in list(marks.items())[:200]
                   if len(value["cells"]) <= 20}
    reverse_sample = {}
    cells_kept = 0
    for source, cells in reverse.items():
        sample = dict(list(cells.items())[:max(0, 200-cells_kept)])
        reverse_sample[source] = sample
        cells_kept += len(sample)
        if cells_kept >= 200:
            break
    return {"marks": mark_sample, "by_source_cell": reverse_sample,
            "omitted_records": [row for row in omitted[:100] if len(row.get("cells", [])) <= 20],
            "truncated": {"kept": len(mark_sample), "omitted": len(marks)-len(mark_sample),
                          "ledger": "figure.marks.jsonl", "ledger_sha256": sha256(directory / "figure.marks.jsonl"),
                          "omitted_records_total": len(omitted)}}


def export_figure(stage, spec, sources, index, messages, before_export):
    import matplotlib as mpl
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from charts import draw, layout_checks
    from readback import readback

    style = spec.get("style", {})
    dpi, transparent = export_settings(spec.get("export", {}))
    if style.keys() - STYLE_KEYS:
        raise ValueError(f"unrecognized style settings: {sorted(style.keys() - STYLE_KEYS)}")
    w_mm, h_mm = [number(v, "size_mm") for v in spec["size_mm"]]
    if min(w_mm, h_mm) <= 0 or (w_mm * h_mm / 25.4 ** 2) * dpi ** 2 > 60_000_000:
        raise ValueError("page dimensions must be positive and raster export must fit 60 megapixels")
    if type(spec.get("columns", 1)) is not int or spec.get("columns", 1) < 1:
        raise ValueError("columns must be a positive integer")
    rc, fonts, font_notes = font_setup(style)
    messages.extend(font_notes)
    with mpl.rc_context(rc), python_warnings.catch_warnings(record=True) as caught:
        python_warnings.simplefilter("always")
        fig = Figure(figsize=(w_mm / 25.4, h_mm / 25.4), dpi=144, layout="constrained")
        canvas = FigureCanvasAgg(fig)
        padding = number(style.get("pad_mm", 2), "style.pad_mm") / 25.4
        fig.get_layout_engine().set(w_pad=padding, h_pad=padding)
        groups, title = draw(fig, spec, sources, index, messages)
        canvas.draw()
        fig.set_layout_engine("none")
        layout_checks(fig, groups, title, messages)
        verification = readback(index, spec["panels"], sources)
        before_export()
        metadata = {"svg": {"Date": None}, "pdf": {"CreationDate": None, "ModDate": None},
                    "png": {"Software": f"Matplotlib {mpl.__version__}"}}
        for fmt in ("svg", "pdf", "png"):
            final = stage / f"figure.{fmt}"
            pending = stage / f".figure.{fmt}"
            try:
                fig.savefig(pending, format=fmt, dpi=dpi, transparent=transparent, metadata=metadata[fmt])
                pending.replace(final)
            except (OSError, ValueError, RuntimeError) as exc:
                messages.append(f"{fmt.upper()} export failed: {exc}")
            finally:
                pending.unlink(missing_ok=True)
        messages.extend(str(item.message) for item in caught
                        if not issubclass(item.category, DeprecationWarning))
    if spec.get("export", {}).get("tiff", False):
        try:
            emit_tiff(stage, dpi)
        except (ImportError, OSError, ValueError) as exc:
            messages.append(f"TIFF export failed: {exc}")
    engine = f"Matplotlib {mpl.__version__}"
    return engine, {"fonts_resolved": fonts, "requested_mm": [w_mm, h_mm], "requested_dpi": dpi,
                    "transparent_requested": transparent}, verification


def check_exports(outputs, messages, settings=None):
    for kind in ("svg", "pdf", "png"):
        if kind not in outputs:
            messages.append(f"Missing {kind.upper()} export")
    svg, pdf, png = (outputs.get(kind, {}) for kind in ("svg", "pdf", "png"))
    if svg.get("inspected") and not svg.get("text_objects"):
        messages.append("SVG has no editable text objects; confirm whether labels were expected")
    fonts = pdf.get("fonts", [])
    if svg.get("text_objects") and pdf.get("inspected") and (not fonts or any(not f["embedded"] for f in fonts)):
        messages.append("PDF font embedding or text retention requires inspection")
    declared = svg.get("declared_fonts", [])
    if declared and fonts:
        def normalize(name):
            return re.sub(r"[^a-z0-9]", "", re.sub(r"^[A-Z]{6}\+", "", name).lower())
        missing = [font["name"] for font in fonts
                   if not any(normalize(font["name"]).startswith(normalize(family)) for family in declared)]
        if missing:
            messages.append(f"PDF fonts {missing} do not match the SVG-declared families {declared}")
    if settings:
        physical, requested = pdf.get("page_mm"), settings.get("requested_mm")
        if physical and requested and any(abs(a - b) > 0.02 for a, b in zip(physical, requested)):
            messages.append("PDF page size differs from requested figure size")
        requested_dpi = settings["requested_dpi"]
        physical_dpi = png.get("dpi")
        if png.get("inspected") and (not physical_dpi or any(abs(d - requested_dpi) > 0.1 for d in physical_dpi)):
            messages.append("PNG metadata does not match requested DPI")
        if requested and png.get("pixels") and any(abs(p - d * requested_dpi / 25.4) > 1
                                                    for p, d in zip(png["pixels"], requested)):
            messages.append("PNG dimensions do not match page size and resolution")
        alpha = png.get("alpha_extrema")
        if settings["transparent_requested"] and png.get("inspected") and (alpha is None or alpha[0] == 255):
            messages.append("requested PNG transparency is absent from the rendered export")


def build(spec, base, out, bundle_data=False, previous=None, changes=None):
    def run(stage):
        index = Index()
        messages = []
        sources, valid, diagnostics = preflight(spec, base)
        if not valid or spec.get("version") != 1 or spec.keys() - TOP or (previous and diagnostics):
            for message in diagnostics:
                print(message, file=sys.stderr)
            return {"status": "blocked", "reason": "Specification validation failed",
                    "errors": diagnostics, "warnings": [], "exports": {}}
        effective, presets = expand_presets({**spec, "panels": valid})
        for message in diagnostics:
            print(message, file=sys.stderr)
        messages.extend(diagnostics)
        source_hashes = {key: source.hash for key, source in sources.items()}
        as_drawn = None

        def guard_mapping():
            nonlocal as_drawn
            data = index.report()
            as_drawn = semantic_digest({"mapping": data, "sources": source_hashes})
            if previous and previous["data_sha256"] != as_drawn:
                # 1.0.x did not index the missing-value callouts.
                missing = {key for key, mark in index.marks.items() if mark["kind"] == "missing"}
                legacy = {**data, "marks": {key: row for key, row in index.marks.items() if key not in missing},
                          "by_source_cell": {source: {
                              cell: [key for key in ids if key not in missing]
                              for cell, ids in cells.items() if any(key not in missing for key in ids)}
                              for source, cells in index.reverse.items()}}
                if not str(previous.get("tool_version", "")).startswith("1.0.") or (
                        previous["data_sha256"] != semantic_digest({"mapping": legacy, "sources": source_hashes})):
                    raise ValueError("style revision changed the input source or source-to-mark mapping")

        renderer, settings, verification = export_figure(stage, effective, sources, index, messages, guard_mapping)
        svg = stage / "figure.svg"
        missing_objects = index.marks.keys() - svg_objects(read_svg(svg)).keys() if svg.is_file() else index.marks.keys()
        if missing_objects:
            messages.append(f"{len(missing_objects)} indexed objects are missing from SVG: {sorted(missing_objects)[:8]}")
        data = index.report()
        if not verification["checked"] or verification["mismatched"]:
            messages.append(f"Geometry readback: {verification['checked']} checked, "
                            f"{verification['mismatched']} mismatches")
        gaps = [row for row in index.omitted if row["reason"] != "explicit filter"]
        if gaps:
            messages.append(f"{len(gaps)} source row(s) missing plotted values; see omitted_records")
        snapshot = save_spec(stage, stage, {**spec, "panels": valid,
                                           "sources": {key: spec["sources"][key] for key in sources}},
                             sources, bundle_data)
        outputs = report_exports(stage, messages)
        check_exports(outputs, messages, settings)
        report = {"status": "partial" if outputs and messages else "completed" if outputs else "blocked",
                  "python": sys.version.split()[0],
                  "renderer": renderer, "settings": settings, "data_sha256": as_drawn,
                  "spec_sha256": sha256(stage / "figure.spec.json"),
                  "sources": {key: {**source.info, "path": snapshot["sources"][key]["path"],
                                    "origin": snapshot["sources"][key]["origin"]}
                              for key, source in sources.items()},
                  "exports": outputs, "checks": {"all_index_ids_present": not bool(missing_objects),
                                                  "geometry_verified": bool(verification["checked"]) and
                                                  not verification["mismatched"] and not missing_objects,
                                                  "human_visual_review": "pending"},
                  "warnings": list(dict.fromkeys(messages)), "errors": diagnostics,
                  "verification": verification, **compact_audit(stage, data)}
        if presets:
            report["applied_preset"] = presets.get("style", presets.get("export"))
            report["applied_presets"] = presets
        if previous:
            report["revision"] = {"data_mapping_sha256_unchanged": True,
                                  "previous_svg_sha256": previous["exports"]["svg"]["sha256"],
                                  "changes": changes}
        return report
    return new_directory(out, run)


def patch_value(obj, key, value, path, receipts):
    before = obj.get(key)
    if before != value:
        obj[key] = value
        receipts.append({"path": path, "before": before, "after": value})


def restyle(previous_directory, change_file, destination, bundle_data):
    baseline_spec = previous_directory / "figure.spec.json"
    spec = load_json(baseline_spec)
    audit = load_json(previous_directory / "figure.audit.json")
    if sha256(baseline_spec) != audit["spec_sha256"]:
        raise ValueError("baseline spec differs from the audited figure")
    if sha256(previous_directory / "figure.svg") != audit["exports"]["svg"]["sha256"]:
        raise ValueError("baseline SVG differs from the audited figure")
    request = load_json(change_file)
    if not request.get("reason") or request.keys() - {"reason", "size_mm", "columns", "style", "export", "panels"}:
        raise ValueError("restyle needs a reason and only accepts documented style keys")
    changes = []
    for key in ("size_mm", "columns"):
        if key in request:
            patch_value(spec, key, request[key], key, changes)
    for section, accepted in (("style", STYLE_KEYS), ("export", EXPORT_KEYS)):
        for key, value in request.get(section, {}).items():
            if key not in accepted:
                raise ValueError(f"unsupported restyle field: {section}.{key}")
            patch_value(spec.setdefault(section, {}), key, value, f"{section}.{key}", changes)
    panels = {panel["id"]: panel for panel in spec["panels"]}
    for pid, change in request.get("panels", {}).items():
        panel = panels[pid]
        for key, value in change.items():
            path = f"panels.{pid}.{key}"
            if key in PANEL_STYLE:
                patch_value(panel, key, value, path, changes)
            elif key in ("x_rotation", "y_rotation"):
                patch_value(panel.setdefault(f"{key[0]}_axis", {}), "rotation", value, path, changes)
            elif key == "series":
                for order, look in value.items():
                    order = int(order)
                    if not 1 <= order <= len(panel.get("series", [])):
                        raise ValueError(f"{path} index {order} is out of range")
                    for attribute, style in look.items():
                        if attribute not in SERIES_STYLE:
                            raise ValueError(f"{path}.{attribute} changes series semantics")
                        patch_value(panel["series"][order-1], attribute, style,
                                    f"{path}.{order}.{attribute}", changes)
            else:
                raise ValueError(f"{path} is outside a style-only edit")
    for change in changes:
        change["reason"] = request["reason"]
    return build(spec, previous_directory, destination, bundle_data, audit, changes)


def edit_supplied_svg(input_svg, instruction_file, out):
    request = load_json(instruction_file)
    export = expand_presets({"export": request.get("export", {})})[0]["export"]
    dpi, transparent = export_settings(export)
    if not request.get("edits"):
        raise ValueError("edit-svg requires at least one edit")

    def run(stage):
        target = stage / "figure.svg"
        revision = edit_svg(input_svg.resolve(), request["edits"], target)
        notes = []
        renderer = None
        try:
            renderer = render_svg(target, dpi, transparent, notes)
            if export.get("tiff") and (stage / "figure.png").is_file():
                emit_tiff(stage, dpi)
        except (ImportError, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
            notes.append(f"Preview rendering stopped: {exc}")
        outputs = report_exports(stage, notes)
        settings = {"requested_mm": svg_page_mm(outputs["svg"]), "requested_dpi": dpi,
                    "transparent_requested": transparent}
        check_exports(outputs, notes, settings)
        return {"status": "partial" if notes else "completed", "renderer": renderer,
                "settings": settings, "exports": outputs, "revision": revision,
                "sources": {"original_svg": {"path": revision["source_svg"], "sha256": revision["source_sha256"]}},
                "warnings": notes, "checks": {"human_visual_review": "pending"}}
    return new_directory(out, run)


def verify(directory):
    audit = load_json(directory / "figure.audit.json")
    problems = []
    if audit["status"] == "completed":
        absent = {"svg", "pdf", "png"} - audit.get("exports", {}).keys()
        if absent:
            problems.append(f"Completed figure is missing export records: {', '.join(sorted(absent))}")
    for kind, item in audit.get("exports", {}).items():
        path = directory / item["path"]
        if not path.is_file() or sha256(path) != item["sha256"]:
            problems.append(f"Missing or changed {kind}: {path}")
    if "spec_sha256" in audit:
        path = directory / "figure.spec.json"
        if not path.is_file() or sha256(path) != audit["spec_sha256"]:
            problems.append("Missing or changed figure.spec.json")
        for key, source in audit["sources"].items():
            path = directory / source["path"]
            if not path.is_file() or sha256(path) != source["sha256"]:
                problems.append(f"Missing or changed source {key}: {path}")
    svg = directory / "figure.svg"
    if svg.is_file():
        ids = svg_objects(read_svg(svg))
        ledger = audit.get("truncated")
        if ledger:
            path = directory / ledger["ledger"]
            if not path.is_file() or sha256(path) != ledger["ledger_sha256"]:
                problems.append("Missing or changed full mark ledger")
                keys = audit.get("marks", {})
            else:
                with path.open(encoding="utf-8") as stream:
                    keys = [row["id"] for line in stream if "id" in (row := json.loads(line))]
        else:
            keys = audit.get("marks", {})
        missing = [key for key in keys if key not in ids]
        if missing:
            problems.append(f"{len(missing)} indexed IDs absent from SVG")
    geometry = audit.get("verification")
    if geometry and (not geometry["checked"] or geometry["mismatched"]):
        problems.append("Saved geometry readback reported a failure")
    if problems:
        for problem in problems:
            print(problem, file=sys.stderr)
        return 1
    print(json.dumps({"status": audit["status"], "checked_exports": list(audit.get("exports", {})),
                      "recorded_geometry": geometry,
                      "human_visual_review": audit.get("checks", {}).get("human_visual_review")},
                     ensure_ascii=False))
    return {"completed": 0, "partial": 2, "blocked": 1}.get(audit["status"], 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=VERSION)
    commands = parser.add_subparsers(dest="command", required=True)
    make = commands.add_parser("build", help="generate editable SVG, PDF, PNG and mapping")
    make.add_argument("spec", type=Path)
    change = commands.add_parser("restyle", help="revise appearance and check mapping equality")
    change.add_argument("baseline", type=Path)
    change.add_argument("patch", type=Path)
    for command in (make, change):
        command.add_argument("out", type=Path)
        command.add_argument("--bundle-data", action="store_true", help="copy original data into output")
        command.add_argument("--result", type=Path, help="update an initialized result.json's path list")
    edit = commands.add_parser("edit-svg", help="change supplied SVG objects by ID")
    edit.add_argument("input", type=Path)
    edit.add_argument("edits", type=Path)
    edit.add_argument("out", type=Path)
    edit.add_argument("--result", type=Path, help="update an initialized result.json's path list")
    init = commands.add_parser("init-result", help="initialize a case's result and contract snapshot")
    init.add_argument("case", type=Path)
    init.add_argument("out", type=Path)
    init.add_argument("--snapshot", type=Path)
    init.add_argument("--status", choices=("blocked", "partial"), default="blocked")
    prep = commands.add_parser("prep", help="read PDF originals into page images, text and candidate tables")
    prep.add_argument("input", type=Path)
    prep.add_argument("out", type=Path)
    prep.add_argument("--page", type=int, action="append")
    prep.add_argument("--dpi", type=int, default=200)
    confirm = commands.add_parser("verify", help="check saved evidence, exported files and editable IDs")
    confirm.add_argument("out", type=Path)
    inspect = commands.add_parser("inspect-svg", help="list SVG dimensions and ID-addressable objects")
    inspect.add_argument("input", type=Path)
    check = commands.add_parser("check-result", help="check case ID and known output contract shape")
    check.add_argument("case", type=Path)
    check.add_argument("result", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "build":
            try:
                spec = load_json(args.spec)
            except (ValueError, OSError) as exc:
                error = str(exc)
                directory, status = new_directory(args.out, lambda _: {
                    "status": "blocked", "reason": error, "warnings": [], "errors": [error], "exports": {}})
                print(f"figure: {error}", file=sys.stderr)
            else:
                directory, status = build(spec, args.spec.resolve().parent, args.out, args.bundle_data)
        elif args.command == "restyle":
            directory, status = restyle(args.baseline.resolve(), args.patch, args.out, args.bundle_data)
        elif args.command == "edit-svg":
            directory, status = edit_supplied_svg(args.input, args.edits, args.out)
        elif args.command == "prep":
            from prep import prepare_pdf
            directory, status = new_directory(args.out, lambda dest: prepare_pdf(
                args.input, dest, args.page, args.dpi, atomic_json))
        elif args.command == "init-result":
            print(init_result(args.case, args.out, args.snapshot, args.status))
            return 0
        elif args.command == "verify":
            return verify(args.out)
        elif args.command == "inspect-svg":
            print(json.dumps(inspect_svg(args.input), ensure_ascii=False))
            for key, element in svg_objects(read_svg(args.input)).items():
                label = "".join(element.itertext()).strip()
                title = " ".join(label.split())[:90]
                print(f"{key}\t{element.tag.rsplit('}', 1)[-1]}\t{title}")
            return 0
        else:
            errors, notes = check_result(args.case, args.result)
            print("FAIL" if errors else "PASS_WITH_NOTES" if notes else "PASS")
            for message in [*errors, *notes]:
                print(message)
            return 1 if errors else 2 if notes else 0
        result = getattr(args, "result", None)
        if result is not None and not link_audit(result.resolve(), directory):
            print(f"Result has no compatible path list; link {directory / 'figure.audit.json'} manually",
                  file=sys.stderr)
        return {"completed": 0, "partial": 2, "blocked": 1}[status]
    except (ImportError, OSError, ValueError, TypeError, KeyError, IndexError,
            subprocess.SubprocessError) as exc:
        print(f"figure: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"figure: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
