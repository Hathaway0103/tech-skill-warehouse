"""Initialize and validate case results without requiring plotting dependencies."""

import json
import os
import tempfile
from pathlib import Path

from sources import load_json


TYPES = {"object": dict, "array": list, "string": str, "number": (int, float),
         "integer": int, "boolean": bool, "null": type(None)}


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", delete=False,
                                     dir=path.parent, suffix=".tmp") as stream:
        temporary = Path(stream.name)
        try:
            json.dump(value, stream, ensure_ascii=False, allow_nan=False, indent=2)
            stream.write("\n")
        except Exception:
            stream.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def case_contract(path):
    case = load_json(path)
    if not isinstance(case, dict) or not case.get("case_id") or "output_contract" not in case:
        raise ValueError(f"{path}: expected case_id and output_contract")
    raw = case["output_contract"]
    shape = raw
    if isinstance(raw, dict):
        shape = next((raw[key] for key in ("schema", "json_schema", "jsonSchema", "fields")
                      if key in raw), raw)
    schema = isinstance(shape, dict) and bool({"properties", "required", "$schema", "type"} & shape.keys())
    if schema:
        fields = dict(shape.get("properties", {}))
        for field in shape.get("required", []):
            fields.setdefault(field, {})
    elif isinstance(shape, dict):
        fields = {key: {} for key in shape}
    elif isinstance(shape, list) and all(isinstance(item, str) for item in shape):
        fields = dict.fromkeys(shape, {})
    else:
        raise ValueError("unrecognized output_contract; read the original case to define the result explicitly")
    return case, shape if schema else None, fields


def placeholder(schema, name=""):
    kind = schema.get("type") if isinstance(schema, dict) else None
    if kind == "object" or isinstance(schema, dict) and "properties" in schema:
        properties = schema.get("properties", {})
        return {key: placeholder(properties.get(key, {}), key) for key in schema.get("required", [])}
    if kind == "array" or not kind and name in {"figures", "files", "artifacts", "warnings", "uncertainties"}:
        return []
    if kind == "string" or not kind and name == "uncertainty":
        return ""
    if not kind and name == "sources":
        return {}
    return None


def init_result(case_path, directory, snapshot=None, status="blocked"):
    case, schema, fields = case_contract(case_path)
    result_path = directory / "result.json"
    if result_path.exists():
        raise ValueError(f"result already exists: {result_path}")
    result = {key: placeholder(item, key) for key, item in fields.items()}
    result["case_id"] = case["case_id"]
    open_fields = [key for key in fields if key not in {"case_id", "status", "output_contract"}]
    notes = [f"Awaiting verified value for $.{key}" for key in open_fields]
    status_spec = fields.get("status", {})
    if isinstance(status_spec, dict) and ("enum" in status_spec or "const" in status_spec):
        choices = status_spec.get("enum", [status_spec.get("const")])
        if status not in choices:
            notes.append(f"Requested status {status!r} is not allowed by the case; set $.status after review")
            status = None
    optional = {"status": status, "output_contract": case["output_contract"],
                "uncertainties": notes}
    for key, value in optional.items():
        if key in fields or schema is None or schema.get("additionalProperties") is not False:
            result[key] = value
    if isinstance(result.get("uncertainty"), str):
        result["uncertainty"] = "\n".join(notes)
    if snapshot:
        atomic_json(snapshot, case["output_contract"])
    elif schema and schema.get("additionalProperties") is False:
        atomic_json(directory / "output_contract.snapshot.json", case["output_contract"])
    atomic_json(result_path, result)
    return result_path


def validate_subset(schema, value, path, limits):
    if schema is True:
        return []
    if schema is False:
        return [f"{path}: forbidden by schema"]
    supported = {"type", "required", "properties", "enum", "const", "items", "anyOf",
                 "additionalProperties", "minItems", "minLength", "minProperties", "$schema",
                 "$id", "title", "description", "default", "examples"}
    limits.update(set(schema) - supported)
    kinds = schema.get("type", list(TYPES))
    kinds = [kinds] if isinstance(kinds, str) else kinds
    if not any(k in TYPES and isinstance(value, TYPES[k]) and
               (k not in ("number", "integer") or type(value) is not bool) for k in kinds):
        return [f"{path}: expected {' or '.join(kinds)}"]
    errors = []
    if "const" in schema and value != schema["const"] or "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: value is outside the schema's allowed values")
    if "anyOf" in schema:
        alternatives = [validate_subset(item, value, path, limits) for item in schema["anyOf"]]
        if all(alternatives):
            errors.append(f"{path}: no anyOf alternative matched")
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        extras = schema.get("additionalProperties", True)
        errors.extend(f"{path}.{key}: required field missing" for key in schema.get("required", []) if key not in value)
        for key, item in value.items():
            errors.extend(validate_subset(properties.get(key, extras), item, f"{path}.{key}", limits))
    if isinstance(value, list) and isinstance(schema.get("items"), (bool, dict)):
        for index, item in enumerate(value):
            errors.extend(validate_subset(schema["items"], item, f"{path}[{index}]", limits))
    for kind, keyword in ((list, "minItems"), (str, "minLength"), (dict, "minProperties")):
        if isinstance(value, kind) and len(value) < schema.get(keyword, 0):
            errors.append(f"{path}: shorter than {keyword}")
    return errors


def local_paths(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from local_paths(item)
    elif isinstance(value, dict):
        if isinstance(value.get("path"), str):
            yield value["path"]
        else:
            for key, item in value.items():
                if key in {"svg", "pdf", "png", "tiff", "preview", "audit", "file", "files", "artifacts"}:
                    yield from local_paths(item)


def check_result(case_path, result_path):
    case, schema, fields = case_contract(case_path)
    result = load_json(result_path)
    if not isinstance(result, dict):
        raise ValueError("result must be a JSON object")
    errors, notes = [], []
    if result.get("case_id") != case["case_id"]:
        errors.append("$.case_id differs from the original case")
    if "output_contract" in result and result["output_contract"] != case["output_contract"]:
        errors.append("$.output_contract differs from the original case")
    if schema is None:
        errors.extend(f"$.{key}: required field missing" for key in fields if key not in result)
    else:
        try:
            from jsonschema.validators import validator_for
        except ImportError:
            limits = set()
            errors.extend(validate_subset(schema, result, "$", limits))
            if limits:
                errors.append("Full JSON Schema validator needed for: " + ", ".join(sorted(limits)))
        else:
            # Contracts refer to local schema definitions. Resolve no external documents.
            from referencing import Registry
            validator = validator_for(schema)
            validator.check_schema(schema)
            errors.extend(f"{item.json_path}: {item.message}" for item in
                          validator(schema, registry=Registry()).iter_errors(result))
    status = str(result.get("status", "")).lower()
    empty = [name for name in fields if name in result and name != "status" and
             result[name] in (None, "", [], {})]
    if status in {"completed", "complete", "success", "ok", "rendered"}:
        if "figures" in empty or "files" in empty or "artifacts" in empty:
            errors.extend(f"$.{name}: completed result has no evidence"
                          for name in empty if name in {"figures", "files", "artifacts", "sources"})
        elif "sources" in empty:
            errors.append("$.sources: completed result has no source evidence")
    elif status in {"partial", "blocked", "failed"}:
        notes.append(f"Reported status is {status}")
    notes.extend(f"$.{field}: empty; review against the work order" for field in empty)
    for field in ("files", "figures", "artifacts"):
        for entry in local_paths(result.get(field)):
            path = Path(entry)
            if not (result_path.parent / path).is_file():
                errors.append(f"$.{field}: missing output {entry}")
    return errors, notes


def link_audit(result_path, directory):
    """Attach measured outputs when the contract's field shape permits a path list."""
    audit_path = directory / "figure.audit.json"
    audit = load_json(audit_path)
    result = load_json(result_path)
    raw = result.get("output_contract")
    snapshot = result_path.parent / "output_contract.snapshot.json"
    if raw is None and snapshot.is_file():
        raw = load_json(snapshot)
    schema = next((raw[key] for key in ("schema", "json_schema", "jsonSchema") if key in raw), raw) if isinstance(raw, dict) else {}
    properties = schema.get("properties", {}) if isinstance(schema, dict) else {}
    paths = [directory / item["path"] for item in audit.get("exports", {}).values()]
    if not paths:
        return False
    paths.append(audit_path)
    paths.extend(directory / name for name in ("figure.spec.json", "figure.marks.jsonl")
                 if (directory / name).is_file())
    relative = [Path(os.path.relpath(path, result_path.parent)).as_posix() for path in paths]
    field = result.get("files")
    items = properties.get("files", {}).get("items", {})
    if isinstance(field, list) and all(isinstance(item, str) for item in field) and (
            items is True or items == {} or isinstance(items, dict) and items.get("type") == "string"):
        result["files"] = list(dict.fromkeys([*field, *relative]))
        atomic_json(result_path, result)
        return True
    return False
