"""Command line entry point for editable, evidence-linked scientific figures."""

import argparse
import json
import os
import sys
from pathlib import Path

from case_delivery import draft_result, file_record, fullcase, load, verified_runs, write_record
from delivery import artifact_path, audit_figure
from figure_model import build
from figure_io import export, inspect, patch_svg
from result_contract import validate
from result_seed import draft_auto
from workflow import compile_workflow


def export_args(parser):
    parser.add_argument("--formats", default="pdf,png")
    parser.add_argument("--dpi", default=300, type=int)
    parser.add_argument("--require-embedded-fonts", action="store_true")
    parser.add_argument("--expect-font", action="append", default=[], metavar="FAMILY",
                        help="verify this PDF font family; repeat for multiple families")
    parser.add_argument("--require-rgb", action="store_true", help="require opaque RGB in PNG/TIFF")
    parser.add_argument("--flatten-rgb", metavar="#RRGGBB", help="composite PNG/TIFF onto this RGB background")


def check_result(case, result):
    if not isinstance(result, dict):
        raise ValueError("result.json must contain an object")
    if "case_id" not in case or result.get("case_id") != case["case_id"]:
        raise ValueError("result case_id must match the original case.json")
    problems, unverified = validate(result, case.get("output_contract"))
    for detail in dict.fromkeys(unverified):
        print(f"unverified: {detail}", file=sys.stderr)
    if problems:
        raise ValueError("\n".join(dict.fromkeys(problems)))
    if unverified:
        print("partial validation: case_id and evaluated constraints match")
        return 2
    print("case_id and evaluated output_contract constraints match")
    return 0


def run_case(args):
    source = args.spec
    specs = [source]
    case_path = args.case
    if source.is_dir():
        specs = sorted(source.glob("*.spec.json"))
        if (source / "spec.json").is_file():
            specs.insert(0, source / "spec.json")
        if not specs:
            raise ValueError("input directory needs spec.json or <name>.spec.json")
        if len(specs) > 1 and (args.name or args.source):
            raise ValueError("--name and --source apply to one specification")
        if not case_path and (source / "case.json").is_file():
            case_path = source / "case.json"
    root = args.output.resolve()
    result_path = root / "result.json"
    evidence_path = root / "case-evidence.json"
    case = load(case_path) if case_path else None
    template = load(args.result_template) if args.result_template else None
    if args.result_template and not case_path:
        raise ValueError("--result-template needs case.json")
    if args.result_template and not isinstance(template, dict):
        raise ValueError("result template must be a JSON object")
    if case_path:
        if not isinstance(case, dict) or "case_id" not in case:
            raise ValueError("case.json does not contain case_id")
        inputs = {*specs, case_path, args.result_template, args.source} - {None}
        for path in (result_path, evidence_path):
            if path.is_symlink() or path.resolve() in {item.resolve() for item in inputs}:
                raise ValueError(f"{path.name} overlaps an input or symlink")
            if path.exists() and not args.replace_result:
                raise ValueError(f"{path.name} exists; use --replace-result or a new output directory")
    records = []
    failures = {}
    names = [args.name or spec.name.removesuffix(".spec.json").removesuffix(".json") for spec in specs]
    if len(set(names)) != len(names):
        raise ValueError("input specifications would produce duplicate figure names")
    formats = list(dict.fromkeys(kind.strip().lower() for kind in args.formats.split(",")))

    def save_draft():
        runs = verified_runs(root, records)
        delivery = {}
        for name in names:
            run = runs.get(name, {})
            delivery[name] = {"artifacts": run.get("artifacts", {}),
                              "missing_formats": run.get("missing_formats", ["svg", *formats]),
                              "problems": failures.get(name, run.get("problems", ["figure not generated"]))}
            if run.get("rejected_exports"):
                delivery[name]["rejected_exports"] = run["rejected_exports"]
        write_record(evidence_path, {"case_id": case["case_id"],
                                     "figures": {name: run["evidence"] for name, run in runs.items()},
                                     "delivery": delivery})
        if template is not None:
            draft, gaps = draft_result(case, template, root, records)
        else:
            draft, gaps = draft_auto(case, runs, file_record(evidence_path), delivery)
        write_record(result_path, draft)
        return gaps

    def checkpoint(path):
        records.append(path)
        save_draft()

    problems = []
    for spec, name in zip(specs, names, strict=True):
        job = argparse.Namespace(**{**vars(args), "spec": spec, "name": name})
        try:
            record, warnings = fullcase(job, checkpoint if case_path else None)
            print(record)
            for warning in dict.fromkeys(load(record).get("warnings", [])):
                print(f"warning: {name}: {warning}", file=sys.stderr)
            problems.extend(f"{name}: {warning}" for warning in warnings)
        except (OSError, ValueError, KeyError, TypeError, OverflowError, RuntimeError, AttributeError, IndexError) as exc:
            if len(specs) == 1 and not case_path:
                raise
            failures[name] = [str(exc)]
            problems.append(f"{name}: {exc}")
    if case_path:
        problems.extend(save_draft())
        print(result_path)
    for problem in problems:
        print(f"review: {problem}", file=sys.stderr)
    return 2 if problems else 0


def check_delivery(case, result_path):
    ledger = result_path.parent / "case-evidence.json"
    if not ledger.is_file():
        return 0
    evidence = load(ledger)
    if evidence["case_id"] != case["case_id"]:
        raise ValueError("case-evidence.json describes a different case")
    incomplete = False
    for name, figure in evidence.get("delivery", {}).items():
        for item in figure["artifacts"].values():
            artifact = artifact_path(result_path.parent, item["path"])
            if file_record(artifact)["sha256"] != item["sha256"]:
                raise ValueError(f"{name}: {item['path']} differs from its verified version")
        if figure["missing_formats"] or figure["problems"]:
            print(f"partial delivery: {name}: outstanding formats {figure['missing_formats']}; "
                  + " | ".join(figure["problems"]), file=sys.stderr)
            incomplete = True
    return 2 if incomplete else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("build", "edit", "workflow"):
        sub = commands.add_parser(command)
        if command == "edit":
            sub.add_argument("source", type=Path)
        sub.add_argument("spec", type=Path)
        sub.add_argument("output", type=Path)
        sub.add_argument("--record", required=True, type=Path)
        if command == "workflow":
            sub.add_argument("--figure-spec", type=Path, help="also save the expanded layout JSON")
    sub = commands.add_parser("inspect")
    sub.add_argument("source", type=Path)
    sub = commands.add_parser("export")
    sub.add_argument("source", type=Path)
    sub.add_argument("prefix", type=Path)
    export_args(sub)
    sub = commands.add_parser("fullcase", help="build, render and audit a spec or directory, optionally draft result.json")
    sub.add_argument("spec", type=Path, help="JSON spec or directory containing spec.json or <name>.spec.json")
    sub.add_argument("output", type=Path, help="output directory")
    sub.add_argument("--name", help="output filename stem, defaulting to the spec stem")
    sub.add_argument("--mode", choices=("auto", "workflow", "build", "edit"), default="auto")
    sub.add_argument("--source", type=Path, help="original SVG for an edit")
    sub.add_argument("--width-mm", type=float)
    sub.add_argument("--height-mm", type=float)
    sub.add_argument("--case", type=Path, help="case.json with output_contract for the result draft")
    sub.add_argument("--result-template", type=Path, help="optional explicit field mappings for result.json")
    sub.add_argument("--replace-result", action="store_true", help="regenerate an existing result.json draft")
    export_args(sub)
    sub = commands.add_parser("draft-result", help="populate case fields from explicitly mapped run records")
    sub.add_argument("case", type=Path)
    sub.add_argument("template", type=Path)
    sub.add_argument("result", type=Path)
    sub.add_argument("--run", type=Path, action="append", default=[], help="figure .run.json, repeat for multiple figures")
    sub = commands.add_parser("check-result")
    sub.add_argument("case", type=Path)
    sub.add_argument("result", type=Path)
    sub.add_argument("--artifact", action="append", default=[], metavar="PATH",
                     help="verify a required path relative to the directory containing result.json")
    sub = commands.add_parser("audit-figure", help="validate a delivered SVG and its two JSON records")
    sub.add_argument("source", type=Path)
    sub.add_argument("evidence", type=Path)
    sub.add_argument("export_report", type=Path)
    sub.add_argument("--formats", default="pdf,png")
    sub.add_argument("--dpi", type=float)
    sub.add_argument("--width-mm", type=float)
    sub.add_argument("--height-mm", type=float)
    args = parser.parse_args()
    try:
        if args.command in {"build", "edit", "workflow"}:
            if args.record.resolve() in {args.output.resolve(), args.spec.resolve()}:
                raise ValueError("--record must be a separate file")
            if args.output.resolve() == args.spec.resolve():
                raise ValueError("output cannot overwrite its specification")
            spec = load(args.spec)
            if not isinstance(spec, dict):
                raise ValueError("spec must be a JSON object; for edits supply sources and operations")
            if args.command == "edit" and "source_svg" in spec and (
                    args.spec.parent / spec["source_svg"]).resolve() != args.source.resolve():
                raise ValueError("source_svg differs from the original SVG argument")
            for chart in spec.get("charts", []):
                if (args.spec.parent / chart["file"]).resolve() == args.record.resolve():
                    raise ValueError("--record cannot overwrite a data source")
            if args.command == "workflow":
                figure_spec = args.figure_spec
                if figure_spec and figure_spec.resolve() in {p.resolve() for p in (args.spec, args.output, args.record)}:
                    raise ValueError("--figure-spec must be a separate file")
                expanded, warnings = compile_workflow(spec)
                record = build(expanded, args.spec.parent, args.output)
                record["warnings"].extend(warnings)
                if figure_spec:
                    for chart in expanded.get("charts", []):
                        table = (args.spec.parent / chart["file"]).resolve()
                        if table in {figure_spec.resolve(), args.record.resolve()}:
                            raise ValueError("expanded spec or record cannot overwrite a data source")
                        try:
                            chart["file"] = Path(os.path.relpath(table, figure_spec.parent)).as_posix()
                        except ValueError:  # Separate drive on Windows.
                            chart["file"] = str(table)
                    write_record(figure_spec, expanded)
            elif args.command == "build":
                record = build(spec, args.spec.parent, args.output)
            else:
                if args.record.resolve() == args.source.resolve():
                    raise ValueError("--record cannot overwrite the original SVG")
                record = patch_svg(args.source, spec, args.output)
            write_record(args.record, record)
            print(args.output)
            for warning in record.get("warnings", []):
                print(f"warning: {warning}", file=sys.stderr)
        elif args.command == "fullcase":
            return run_case(args)
        elif args.command == "draft-result":
            if args.result.resolve() in {path.resolve() for path in (args.case, args.template, *args.run)}:
                raise ValueError("result must use a separate path")
            result, gaps = draft_result(load(args.case), load(args.template), args.result.resolve().parent, args.run)
            write_record(args.result, result)
            print(args.result)
            for gap in dict.fromkeys(gaps):
                print(f"review: {gap}", file=sys.stderr)
            return 2 if gaps else 0
        elif args.command == "inspect":
            print(json.dumps(inspect(args.source), ensure_ascii=False, indent=2))
        elif args.command == "export":
            formats = list(dict.fromkeys(item.strip().lower() for item in args.formats.split(",")))
            record = export(args.source, args.prefix, formats, args.dpi, args.require_embedded_fonts,
                            expected_fonts=args.expect_font, require_rgb=args.require_rgb, flatten_rgb=args.flatten_rgb)
            report = args.prefix.parent / (args.prefix.name + ".export.json")
            write_record(report, record)
            print(report)
            for warning in record["warnings"]:
                print(f"warning: {warning}", file=sys.stderr)
            if record["status"] != "success":
                return 1
        elif args.command == "audit-figure":
            formats = [kind.strip().lower() for kind in args.formats.split(",")]
            problems = audit_figure(args.source.resolve(), load(args.evidence), load(args.export_report), formats,
                                    dpi=args.dpi, width=args.width_mm, height=args.height_mm)
            if problems:
                raise ValueError("\n".join(problems))
            print("SVG, evidence and requested exports agree")
        else:
            for name in args.artifact:
                artifact_path(args.result.resolve().parent, name)
            case = load(args.case)
            contract_status = check_result(case, load(args.result))
            return max(contract_status, check_delivery(case, args.result.resolve()))
    except (OSError, ValueError, KeyError, TypeError, OverflowError, RuntimeError, AttributeError, IndexError) as exc:
        print(f"{args.command}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
