"""Command line entry point for editable, evidence-linked scientific figures."""

import argparse
import json
import sys
from pathlib import Path

from figure_model import build
from figure_io import export, inspect, patch_svg


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_record(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def schema_errors(value, schema, path="$"):
    if isinstance(schema, list):
        if isinstance(value, dict):
            for item in schema:
                name = item if isinstance(item, str) else item.get("name", item.get("field")) if isinstance(item, dict) else None
                if isinstance(name, str) and name not in value and not (isinstance(item, dict) and item.get("required") is False):
                    yield f"{path}.{name}: missing"
        return
    if not isinstance(schema, dict):
        return
    for key in ("json_schema", "schema"):
        if isinstance(schema.get(key), dict):
            yield from schema_errors(value, schema[key], path)
            return
    kinds = {"object": dict, "array": list, "string": str, "boolean": bool,
             "integer": int, "number": (int, float), "null": type(None)}
    expected = schema.get("type")
    if isinstance(expected, str) and expected in kinds:
        if not isinstance(value, kinds[expected]) or (expected in {"number", "integer"} and isinstance(value, bool)):
            yield f"{path}: expected {expected}"
            return
    if "enum" in schema and value not in schema["enum"]:
        yield f"{path}: value is outside enum"
    if "const" in schema and value != schema["const"]:
        yield f"{path}: differs from const"
    if isinstance(value, list) and "items" in schema:
        for i, item in enumerate(value):
            yield from schema_errors(item, schema["items"], f"{path}[{i}]")
    if not isinstance(value, dict):
        return
    if "$ref" in schema or "oneOf" in schema or "anyOf" in schema:
        return
    properties = schema.get("properties", schema.get("fields", schema.get("required_fields", {})))
    if isinstance(properties, list):
        yield from schema_errors(value, properties, path)
        properties = {}
    if not properties and not any(key in schema for key in ("type", "required", "properties", "fields", "required_fields")):
        properties = schema
        required = [key for key, rule in properties.items()
                    if not isinstance(rule, dict) or rule.get("required") is not False]
    else:
        required = schema.get("required", [])
    if isinstance(required, list):
        for key in required:
            if isinstance(key, str) and key not in value:
                yield f"{path}.{key}: missing"
    if isinstance(properties, dict):
        for key, rule in properties.items():
            if key in value:
                yield from schema_errors(value[key], rule, f"{path}.{key}")


def check_result(case, result):
    if not isinstance(result, dict):
        raise ValueError("result.json must contain an object")
    if "case_id" not in case or result.get("case_id") != case["case_id"]:
        raise ValueError("result case_id must match the original case.json")
    problems = list(schema_errors(result, case.get("output_contract", {})))
    if problems:
        raise ValueError("\n".join(problems))
    print("case_id and recognized output_contract constraints match")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("build", "edit"):
        sub = commands.add_parser(command)
        if command == "edit":
            sub.add_argument("source", type=Path)
        sub.add_argument("spec", type=Path)
        sub.add_argument("output", type=Path)
        sub.add_argument("--record", required=True, type=Path)
    sub = commands.add_parser("inspect")
    sub.add_argument("source", type=Path)
    sub = commands.add_parser("export")
    sub.add_argument("source", type=Path)
    sub.add_argument("prefix", type=Path)
    sub.add_argument("--formats", default="pdf,png")
    sub.add_argument("--dpi", default=300, type=int)
    sub.add_argument("--require-embedded-fonts", action="store_true")
    sub = commands.add_parser("check-result")
    sub.add_argument("case", type=Path)
    sub.add_argument("result", type=Path)
    args = parser.parse_args()
    try:
        if args.command in {"build", "edit"}:
            if args.record.resolve() in {args.output.resolve(), args.spec.resolve()}:
                raise ValueError("--record must be a separate file")
            if args.output.resolve() == args.spec.resolve():
                raise ValueError("output cannot overwrite its specification")
            spec = load(args.spec)
            if args.command == "build":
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
            record = export(args.source, args.prefix, formats, args.dpi, args.require_embedded_fonts)
            report = args.prefix.parent / (args.prefix.name + ".export.json")
            write_record(report, record)
            print(report)
            if record["status"] != "success":
                return 1
        else:
            check_result(load(args.case), load(args.result))
    except (OSError, ValueError, KeyError, TypeError, OverflowError, RuntimeError) as exc:
        print(f"{args.command}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
