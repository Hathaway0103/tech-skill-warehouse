"""Command line entry point for editable, evidence-linked scientific figures."""

import argparse
import json
import sys
from pathlib import Path

from figure_model import build
from figure_io import export, inspect, patch_svg
from result_contract import validate
from workflow import compile_workflow


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_record(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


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
    sub.add_argument("--formats", default="pdf,png")
    sub.add_argument("--dpi", default=300, type=int)
    sub.add_argument("--require-embedded-fonts", action="store_true")
    sub.add_argument("--expect-font", action="append", default=[], metavar="FAMILY",
                     help="verify this PDF font family; repeat for multiple families")
    sub.add_argument("--require-rgb", action="store_true", help="require RGB with no transparency in PNG/TIFF")
    sub.add_argument("--flatten-rgb", metavar="#RRGGBB", help="composite PNG/TIFF onto this RGB background")
    sub = commands.add_parser("check-result")
    sub.add_argument("case", type=Path)
    sub.add_argument("result", type=Path)
    args = parser.parse_args()
    try:
        if args.command in {"build", "edit", "workflow"}:
            if args.record.resolve() in {args.output.resolve(), args.spec.resolve()}:
                raise ValueError("--record must be a separate file")
            if args.output.resolve() == args.spec.resolve():
                raise ValueError("output cannot overwrite its specification")
            spec = load(args.spec)
            if args.command == "workflow":
                figure_spec = args.figure_spec
                if figure_spec and figure_spec.resolve() in {p.resolve() for p in (args.spec, args.output, args.record)}:
                    raise ValueError("--figure-spec must be a separate file")
                expanded, warnings = compile_workflow(spec)
                record = build(expanded, args.spec.parent, args.output)
                record["warnings"].extend(warnings)
                if figure_spec:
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
        else:
            return check_result(load(args.case), load(args.result))
    except (OSError, ValueError, KeyError, TypeError, OverflowError, RuntimeError) as exc:
        print(f"{args.command}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
