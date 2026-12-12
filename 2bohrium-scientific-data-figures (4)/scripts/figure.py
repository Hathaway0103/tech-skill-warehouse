"""Command-line entry point for a source-bound scientific figure workflow."""

import argparse
import copy
import os
import shutil
import subprocess
import sys
import tempfile
import warnings as python_warnings
from pathlib import Path

from artifacts import edit_svg, inspect_svg, parse_svg, render_svg, report_exports, semantic_digest, svg_objects
from sources import Index, Source, identifier, load_json, number, sha256, write_json


VERSION = "1.0.2"
STYLE_KEYS = {"font_family", "font_size", "line_width", "marker_size", "background",
              "spine_width", "label_size", "tick_size", "legend_size", "pad_mm"}
PANEL_STYLE = {"legend", "grid", "letter"}
SERIES_STYLE = {"color", "marker", "linestyle", "hatch", "edgecolor", "error_color"}
EXPORT_KEYS = {"dpi", "transparent", "tiff"}
CJK_FAMILIES = ("Noto Sans CJK JP", "Noto Sans CJK SC", "Noto Sans SC", "Source Han Sans SC",
                "Source Han Sans CN", "Microsoft YaHei", "PingFang SC", "SimHei",
                "WenQuanYi Zen Hei")


def new_directory(destination, operation):
    destination = destination.resolve()
    if destination.exists():
        raise ValueError(f"choose a new output directory: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".figure-", dir=destination.parent) as temp:
        staged = Path(temp) / "figure"
        staged.mkdir()
        operation(staged, destination)
        if destination.exists():
            raise ValueError(f"output directory appeared during render: {destination}")
        try:
            staged.rename(destination)
        except PermissionError:
            # Windows can refuse directory renames while a renderer or scanner holds a file.
            destination.mkdir()
            try:
                for item in sorted(staged.iterdir(), key=lambda path: path.name.endswith(".audit.json")):
                    target = destination / item.name
                    if item.is_dir():
                        shutil.copytree(item, target)
                    else:
                        shutil.copyfile(item, target)
            except OSError:
                shutil.rmtree(destination)
                raise
    print(destination)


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

    with Image.open(directory / "figure.png") as image:
        image.save(directory / "figure.tiff", dpi=(dpi, dpi), compression="raw")


def export_figure(stage, spec, sources, index, messages):
    import matplotlib as mpl
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from charts import draw, layout_checks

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
        metadata = {"svg": {"Date": None}, "pdf": {"CreationDate": None, "ModDate": None},
                    "png": {"Software": f"Matplotlib {mpl.__version__}"}}
        for fmt in ("svg", "pdf", "png"):
            fig.savefig(stage / f"figure.{fmt}", dpi=dpi, transparent=transparent,
                        metadata=metadata[fmt])
        messages.extend(str(item.message) for item in caught
                        if not issubclass(item.category, DeprecationWarning))
    if spec.get("export", {}).get("tiff", False):
        emit_tiff(stage, dpi)
    engine = f"Matplotlib {mpl.__version__}"
    return engine, {"fonts_resolved": fonts, "requested_mm": [w_mm, h_mm], "requested_dpi": dpi,
                    "transparent_requested": transparent}


def check_exports(outputs, messages, settings=None):
    if not outputs["svg"]["text_objects"]:
        messages.append("SVG has no editable text objects; confirm whether labels were expected")
    fonts = outputs["pdf"]["fonts"]
    if outputs["svg"]["text_objects"] and (not fonts or any(not f["embedded"] for f in fonts)):
        messages.append("PDF font embedding or text retention requires inspection")
    if settings:
        physical = outputs["pdf"]["page_mm"]
        requested = settings["requested_mm"]
        if any(abs(a - b) > 0.02 for a, b in zip(physical, requested)):
            messages.append("PDF page size differs from requested figure size")
        requested_dpi = settings["requested_dpi"]
        physical_dpi = outputs["png"]["dpi"]
        if not physical_dpi or any(abs(d - requested_dpi) > 0.1 for d in physical_dpi):
            messages.append("PNG metadata does not match requested DPI")
        if any(abs(p - d * requested_dpi / 25.4) > 1
               for p, d in zip(outputs["png"]["pixels"], requested)):
            messages.append("PNG dimensions do not match page size and resolution")
        if settings["transparent_requested"] and outputs["png"]["alpha_extrema"] is None:
            messages.append("requested PNG transparency has no alpha channel")


def build(spec, base, out, bundle_data=False, previous=None, changes=None):
    if spec.get("version") != 1:
        raise ValueError("figure specification requires version=1")
    sources = {identifier(key): Source(key, options, base) for key, options in spec["sources"].items()}

    def run(stage, destination):
        index = Index()
        messages = []
        renderer, settings = export_figure(stage, spec, sources, index, messages)
        tree = parse_svg(stage / "figure.svg")
        missing_objects = index.marks.keys() - svg_objects(tree).keys()
        if missing_objects:
            raise ValueError(f"missing SVG IDs for indexed marks: {sorted(missing_objects)[:8]}")
        data = index.report()
        source_hashes = {key: source.hash for key, source in sources.items()}
        as_drawn = semantic_digest({"mapping": data, "sources": source_hashes})
        if previous and previous["data_sha256"] != as_drawn:
            raise ValueError("style revision changed the input source or source-to-mark mapping")
        snapshot = save_spec(stage, destination, spec, sources, bundle_data)
        outputs = report_exports(stage)
        check_exports(outputs, messages, settings)
        report = {"status": "review_required" if messages else "rendered",
                  "tool_version": VERSION, "python": sys.version.split()[0],
                  "renderer": renderer, "settings": settings, "data_sha256": as_drawn,
                  "spec_sha256": sha256(stage / "figure.spec.json"),
                  "sources": {key: {**source.info, "path": snapshot["sources"][key]["path"],
                                    "origin": snapshot["sources"][key]["origin"]}
                              for key, source in sources.items()},
                  "exports": outputs, "checks": {"all_index_ids_present": True,
                                                  "human_visual_review": "pending"},
                  "warnings": list(dict.fromkeys(messages)), **data}
        if previous:
            report["revision"] = {"data_mapping_sha256_unchanged": True,
                                  "previous_svg_sha256": previous["exports"]["svg"]["sha256"],
                                  "changes": changes}
        write_json(stage / "figure.audit.json", report)
    new_directory(out, run)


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
    build(spec, previous_directory, destination, bundle_data, audit, changes)


def edit_supplied_svg(input_svg, instruction_file, out):
    request = load_json(instruction_file)
    dpi, transparent = export_settings(request.get("export", {}))
    if not request.get("edits"):
        raise ValueError("edit-svg requires at least one edit")

    def run(stage, _):
        target = stage / "figure.svg"
        revision = edit_svg(input_svg.resolve(), request["edits"], target)
        notes = []
        renderer = render_svg(target, dpi, transparent, notes)
        if request.get("export", {}).get("tiff"):
            emit_tiff(stage, dpi)
        outputs = report_exports(stage)
        check_exports(outputs, notes)
        write_json(stage / "figure.audit.json",
                   {"status": "review_required", "tool_version": VERSION, "renderer": renderer,
                    "dpi_requested": dpi, "exports": outputs, "revision": revision,
                    "warnings": notes, "checks": {"human_visual_review": "pending"}})
    new_directory(out, run)


def check_result(case_path, result_path):
    from jsonschema import validators

    case, result = load_json(case_path), load_json(result_path)
    if result.get("case_id") != case["case_id"]:
        raise ValueError("result case_id differs from the original case")
    contract = case["output_contract"]
    if isinstance(contract, dict) and "schema" in contract:
        contract = contract["schema"]
    if isinstance(contract, dict) and ({"properties", "required", "$schema"} & contract.keys()):
        validator = validators.validator_for(contract)
        validator.check_schema(contract)
        validator(contract).validate(result)
        print("case_id and JSON Schema passed; review artifacts and any prose constraints")
    else:
        fields = contract.get("fields") if isinstance(contract, dict) else contract
        if isinstance(fields, dict):
            fields = list(fields)
        if not isinstance(fields, list) or not all(isinstance(key, str) for key in fields):
            raise ValueError("output_contract is not a recognized schema/field list; inspect it directly")
        missing = set(fields) - result.keys()
        if missing:
            raise ValueError(f"missing contract fields: {sorted(missing)}")
        print("case_id and named fields passed; review all contract constraints")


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
    edit = commands.add_parser("edit-svg", help="change supplied SVG objects by ID")
    edit.add_argument("input", type=Path)
    edit.add_argument("edits", type=Path)
    edit.add_argument("out", type=Path)
    inspect = commands.add_parser("inspect-svg", help="list SVG dimensions and ID-addressable objects")
    inspect.add_argument("input", type=Path)
    check = commands.add_parser("check-result", help="check case ID and known output contract shape")
    check.add_argument("case", type=Path)
    check.add_argument("result", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "build":
            build(load_json(args.spec), args.spec.resolve().parent, args.out, args.bundle_data)
        elif args.command == "restyle":
            restyle(args.baseline.resolve(), args.patch, args.out, args.bundle_data)
        elif args.command == "edit-svg":
            edit_supplied_svg(args.input, args.edits, args.out)
        elif args.command == "inspect-svg":
            print(inspect_svg(args.input))
            for key, element in svg_objects(parse_svg(args.input)).items():
                label = "".join(element.itertext()).strip()
                title = " ".join(label.split())[:90]
                print(f"{key}\t{element.tag.rsplit('}', 1)[-1]}\t{title}")
        else:
            check_result(args.case, args.result)
    except (ImportError, OSError, ValueError, TypeError, KeyError, IndexError,
            subprocess.SubprocessError) as exc:
        print(f"figure: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"figure: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
