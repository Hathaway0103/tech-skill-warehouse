"""Command line entry point for editable, evidence-linked scientific figures."""

import argparse
import json
import sys
from xml.etree.ElementTree import ParseError
from pathlib import Path

from figure_model import build
from visual_encoding import verify
from pathway import compile_pathway, verify_sources
from panel import render_panels
from delivery import audit, assemble
from figure_io import export, inspect, patch_svg


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


SPEC_REQUIRED = {"pathway": ("sources", "nodes", "edges"),
                 "build": ("sources",),
                 "edit": ("sources",)}


def normalize_spec(spec, path):
    """Model-authored specs usually get `sources` right, but a list is the common slip.
    Accept both shapes here, and fail with one readable line when it is neither."""
    if not isinstance(spec, dict):
        raise ValueError(f"{path.name}: a spec must be a JSON object, got {type(spec).__name__}")
    sources = spec.get("sources", {})
    if isinstance(sources, list):
        converted = {}
        for item in sources:
            if not isinstance(item, dict):
                raise ValueError(f"{path.name}: sources entries must be objects, got {type(item).__name__}")
            key = item.get("id") or item.get("source_id") or item.get("name")
            if not key:
                raise ValueError(f"{path.name}: a list-form sources entry needs an id, e.g. {{\"id\": \"s1\", \"file\": ...}}")
            if key in converted:
                raise ValueError(f"{path.name}: duplicate source id {key!r}")
            converted[key] = {k: v for k, v in item.items() if k not in ("id", "source_id")}
        spec["sources"] = converted
    elif not isinstance(sources, dict):
        raise ValueError(f"{path.name}: sources must be an object keyed by id, got {type(sources).__name__}")
    return spec


def require_spec_keys(spec, command, path):
    if "panels" in spec and command!="edit":
        for child in spec["panels"]:
            normalize_spec(child,path)
        return
    required = list(SPEC_REQUIRED[command])
    # auto 布局会现编图例，手排规格则必须自己给。
    if command == "pathway" and spec.get("layout", "manual") != "auto":
        required.append("legend")
    missing = [key for key in required if key not in spec]
    if missing:
        raise ValueError(f"{path.name}: {command} needs these keys: {', '.join(missing)}; "
                         "see references/pathway.md for a minimal spec")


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


def simple_schema(schema, keywords):
    if not isinstance(schema, dict) or schema.keys() - keywords:
        return False
    properties = schema.get("properties", {})
    if not isinstance(properties, dict) or not isinstance(schema.get("type", "object"), str):
        return False
    return (all(simple_schema(child, keywords) for child in properties.values())
            and ("items" not in schema or simple_schema(schema["items"], keywords)))


def check_result(case, result):
    if not isinstance(result, dict):
        raise ValueError("result.json must contain an object")
    if result.get("_unfilled"):
        raise ValueError("unfilled result fields: "+", ".join(result["_unfilled"]))
    if "case_id" not in case or result.get("case_id") != case["case_id"]:
        raise ValueError("result case_id must match the original case.json")
    contract = case.get("output_contract", {})
    schema = contract
    if isinstance(contract, dict):
        schema = contract.get("json_schema", contract.get("schema", contract))
    explicit = isinstance(contract, dict) and "json_schema" in contract
    if isinstance(schema, dict):
        # An explicitly declared dialect takes precedence over the compact field-list syntax.
        explicit |= bool({"$schema", "$ref", "anyOf", "allOf", "oneOf"} & schema.keys())
        compact = (isinstance(schema.get("properties"), list)
                   or "fields" in schema or "required_fields" in schema)
        standard = explicit or (not compact and bool({
            "properties", "additionalProperties", "patternProperties", "type", "not", "if",
            "$defs", "definitions", "dependentRequired", "unevaluatedProperties",
        } & schema.keys()))
    else:
        standard = explicit or isinstance(schema, bool)
    if standard:
        try:
            from jsonschema.validators import validator_for
            from jsonschema.exceptions import SchemaError, ValidationError
            from referencing.exceptions import Unresolvable
        except ImportError:
            # Keep the historical lightweight path for simple object schemas.
            basic = {"type", "properties", "items", "required", "enum", "const", "description", "title"}
            if explicit or not simple_schema(schema, basic):
                raise ValueError("install jsonschema>=4.18 for this output_contract") from None
        else:
            if not isinstance(schema, (dict, bool)):
                raise ValueError("invalid JSON Schema: expected an object or boolean")
            if isinstance(schema, dict) and "$schema" in schema and not isinstance(schema["$schema"], str):
                raise ValueError("invalid JSON Schema: $schema must be a URI string")
            validator = validator_for(schema, default=None) if isinstance(schema, dict) and "$schema" in schema else validator_for(schema)
            if validator is None:
                raise ValueError(f"unsupported JSON Schema dialect {schema['$schema']!r}")
            try:
                validator.check_schema(schema)
                validator(schema).validate(result)
            except SchemaError as exc:
                raise ValueError(f"invalid JSON Schema at {exc.json_path}: {exc.message}") from None
            except ValidationError as exc:
                raise ValueError(f"{exc.json_path}: {exc.message}") from None
            except Unresolvable as exc:
                raise ValueError(f"unresolved JSON Schema reference: {exc}") from None
            print("case_id and JSON Schema match")
            return
    problems = list(schema_errors(result, contract))
    if problems:
        raise ValueError("\n".join(problems))
    print("case_id and recognized output_contract constraints match")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("build", "pathway", "edit"):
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
    sub = commands.add_parser("audit")
    sub.add_argument("evidence",type=Path)
    sub.add_argument("out",type=Path)
    sub = commands.add_parser("result")
    for option in ("case","out","svg","evidence","export","audit"):
        sub.add_argument("--"+option,type=Path,required=option not in ("export","audit"))
    sub = commands.add_parser("check-result")
    sub.add_argument("case", type=Path)
    sub.add_argument("result", type=Path)
    sub.add_argument("--svg", type=Path)
    sub.add_argument("--evidence", type=Path)
    args = parser.parse_args()
    try:
        if args.command in {"build", "pathway", "edit"}:
            if args.record.resolve() in {args.output.resolve(), args.spec.resolve()}:
                raise ValueError("--record must be a separate file")
            if args.output.resolve() == args.spec.resolve():
                raise ValueError("output cannot overwrite its specification")
            spec = normalize_spec(load(args.spec), args.spec)
            require_spec_keys(spec, args.command, args.spec)
            protected = set()
            for section in [spec,*spec.get("panels",[])]:
                for src in section.get("sources",{}).values():
                    protected.add((args.spec.parent/src["file"]).resolve())
                for chart in section.get("charts",[])+([section["chart"]] if "chart" in section else []):
                    protected.add((args.spec.parent/chart["file"]).resolve())
            if protected.intersection({args.record.resolve(), args.output.resolve()}):
                raise ValueError("choose separate output paths to preserve the input materials")
            if "panels" in spec and args.command!="edit":
                record = render_panels(spec,args.spec.parent,args.output)
            elif args.command == "pathway":
                record = compile_pathway(spec, args.spec.parent, args.output)
            elif args.command == "build":
                issues = verify_sources(spec,args.spec.parent)
                record = build(spec, args.spec.parent, args.output)
                record["warnings"].extend(issues)
            else:
                if args.record.resolve() == args.source.resolve():
                    raise ValueError("--record cannot overwrite the original SVG")
                issues = verify_sources(spec,args.spec.parent)
                record = patch_svg(args.source, spec, args.output)
                record["warnings"] = issues
            write_record(args.record, record)
            print(args.output)
            for warning in record.get("warnings", []):
                print(f"warning: {warning}", file=sys.stderr)
        elif args.command in {"audit","result"}:
            if any(p.resolve()==args.out.resolve() for k,p in vars(args).items() if k!="out" and isinstance(p,Path)):
                raise ValueError("choose an output separate from input files")
            if args.command=="audit":
                write_record(args.out,audit(load(args.evidence)))
            else:
                case,result = assemble(args,load)
                write_record(args.out,result)
                missing = result.get("_unfilled",[])
                if missing:
                    print("result: unfilled fields: "+", ".join(missing),file=sys.stderr)
                check_result(case,result)
                if missing:
                    return 1
            print(args.out)
        elif args.command == "inspect":
            print(json.dumps(inspect(args.source), ensure_ascii=False, indent=2))
        elif args.command == "export":
            formats = list(dict.fromkeys(item.strip().lower() for item in args.formats.split(",")))
            record = export(args.source, args.prefix, formats, args.dpi, args.require_embedded_fonts)
            report = args.prefix.parent / (args.prefix.name + ".export.json")
            write_record(report, record)
            print(report)
            if record["status"] != "success":
                for kind, message in record["errors"].items():
                    print(f"export: {kind}: {message}", file=sys.stderr)
                for note in record["notes"]:
                    print(f"export: note: {note}", file=sys.stderr)
                print(f"export: status={record['status']}; {report} lists what was produced",
                      file=sys.stderr)
                return 1
        else:
            if bool(args.svg) != bool(args.evidence):
                raise ValueError("use --svg and --evidence together")
            check_result(load(args.case), load(args.result))
            if args.svg:
                evidence = load(args.evidence)
                verify(args.svg, evidence.get("data_mapping", []))
                if "changes" in evidence:
                    from figure_io import digest
                    if digest(args.svg) != evidence.get("sha256"):
                        raise ValueError("edited SVG differs from changes receipt")
    except (OSError, ParseError, ValueError, KeyError, TypeError, AttributeError, IndexError,
            OverflowError, RuntimeError) as exc:
        print(f"{args.command}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
