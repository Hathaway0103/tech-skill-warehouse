"""Validate the supported local result-contract vocabulary, reporting gaps."""

import json
import re
from urllib.parse import unquote


TYPES = {"object": dict, "array": list, "string": str, "boolean": bool,
         "integer": int, "number": (int, float), "null": type(None)}
RULES = {"type", "enum", "const", "required", "properties", "items", "additionalProperties",
         "$ref", "allOf", "oneOf", "anyOf", "minItems", "maxItems", "minLength", "maxLength"}
ANNOTATIONS = {"$defs", "definitions", "$id", "$schema", "$comment", "title",
               "description", "examples", "default", "deprecated", "readOnly", "writeOnly"}
LEGACY_DIALECTS = {f"http://json-schema.org/draft-{version:02d}/schema" for version in (4, 6, 7)}
MODERN_DIALECTS = {f"https://json-schema.org/draft/{version}/schema" for version in ("2019-09", "2020-12")}


def pointer(path, key):
    return path + "/" + str(key).replace("~", "~0").replace("/", "~1")


def json_equal(left, right):
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(json_equal(left[k], right[k]) for k in left)
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(json_equal(a, b) for a, b in zip(left, right))
    return left == right


def matches_type(value, name):
    if name == "integer" and isinstance(value, float):
        return value.is_integer()
    if name in {"integer", "number"} and isinstance(value, bool):
        return False
    return isinstance(value, TYPES[name])


def legacy_fields(fields):
    if isinstance(fields, list):
        fields = {
            entry if isinstance(entry, str) else entry.get("name", entry.get("field")):
            None if isinstance(entry, str) else entry
            for entry in fields if isinstance(entry, (str, dict))
        }
    if not isinstance(fields, dict) or any(not isinstance(k, str) for k in fields):
        return None
    required, properties = [], {}
    for key, value in fields.items():
        if not isinstance(value, dict) or value.get("required") is not False:
            required.append(key)
        if isinstance(value, dict):
            properties[key] = {k: v for k, v in value.items()
                               if k not in {"name", "field"} and not (k == "required" and type(v) is bool)}
        elif isinstance(value, str) and value in TYPES:
            properties[key] = {"type": value}
        elif isinstance(value, str) and value != key:
            properties[key] = value
    return {"type": "object", "required": required, "properties": properties}


def local_ref(root, ref):
    if not isinstance(ref, str) or not ref.startswith("#"):
        raise ValueError("external schema reference")
    if ref == "#":
        return root, "#"
    path = unquote(ref[1:])
    if not path.startswith("/"):
        raise ValueError("named schema anchors are unsupported")
    target = root
    try:
        for raw in path[1:].split("/"):
            if re.search(r"~(?![01])", raw):
                raise ValueError("invalid JSON Pointer escape")
            token = raw.replace("~1", "/").replace("~0", "~")
            if isinstance(target, list) and re.fullmatch(r"0|[1-9][0-9]*", token):
                target = target[int(token)]
            else:
                target = target[token]
    except (KeyError, TypeError, IndexError) as exc:
        raise ValueError("unresolved local schema reference") from exc
    return target, "#" + path


def validate(value, contract):
    if isinstance(contract, dict):
        wrapper = next((key for key in ("json_schema", "schema") if key in contract
                        and isinstance(contract[key], (dict, bool))), None)
        if wrapper:
            errors, gaps = validate(value, contract[wrapper])
            for key in contract.keys() - {wrapper} - ANNOTATIONS:
                gaps.append(f"$: wrapper field {key!r} needs separate review")
            return errors, gaps
        for key in ("fields", "required_fields"):
            if key in contract:
                converted = legacy_fields(contract[key])
                if converted is None:
                    return [], [f"$: invalid {key} declaration"]
                contract = {**converted, **{k: v for k, v in contract.items() if k != key}}
                break
        if contract and not (contract.keys() & (RULES | ANNOTATIONS)) and not any(
            key in contract for key in ("not", "if", "then", "else", "patternProperties", "dependentRequired")
        ):
            contract = legacy_fields(contract)
    elif isinstance(contract, list):
        contract = legacy_fields(contract)
    return check(value, contract, contract, "$", "#", set())


def check(value, schema, root, path, location, active):
    if schema is False:
        return [f"{path}: rejected by false schema"], []
    if schema is True:
        return [], []
    if not isinstance(schema, dict):
        return [], [f"{path} ({location}): review non-schema constraint {json.dumps(schema, ensure_ascii=False)}"]
    marker = location, path
    if marker in active or len(active) >= 80:
        return [], [f"{path} ({location}): cyclic or overly deep schema evaluation"]
    active.add(marker)
    try:
        return check_object(value, schema, root, path, location, active)
    finally:
        active.remove(marker)


def check_object(value, schema, root, path, location, active):
    errors = []
    gaps = [f"{path} ({pointer(location, key)}): unsupported constraint {key!r}"
            for key in schema if key not in RULES | ANNOTATIONS]
    if schema is not root and "$id" in schema:
        return [], [f"{path} ({location}/$id): nested schema resource requires separate validation"]
    dialect = root.get("$schema")
    if dialect is not None:
        dialect = str(dialect).rstrip("#")
        if schema is root and dialect not in LEGACY_DIALECTS | MODERN_DIALECTS:
            return [], [f"{path} ({location}/$schema): unsupported schema dialect {dialect!r}"]

    def descend(item, rule, item_path, rule_path):
        child_errors, child_gaps = check(item, rule, root, item_path, rule_path, active)
        errors.extend(child_errors)
        gaps.extend(child_gaps)

    if "$ref" in schema:
        try:
            target, target_path = local_ref(root, schema["$ref"])
        except ValueError as exc:
            gaps.append(f"{path} ({location}/$ref): {exc}: {schema['$ref']!r}")
        else:
            descend(value, target, path, target_path)
        if dialect in LEGACY_DIALECTS:
            return errors, gaps

    for key in ("allOf", "anyOf", "oneOf"):
        if key not in schema:
            continue
        branches = schema[key]
        if not isinstance(branches, list) or not branches:
            gaps.append(f"{path} ({location}/{key}): expected a nonempty schema array")
            continue
        branch_results = [check(value, rule, root, path, f"{location}/{key}/{i}", active)
                          for i, rule in enumerate(branches)]
        if key == "allOf":
            for failures, unknown in branch_results:
                errors.extend(failures)
                gaps.extend(unknown)
            continue
        passed = sum(not failures and not unknown for failures, unknown in branch_results)
        possible = [unknown for failures, unknown in branch_results if not failures and unknown]
        if not passed and not possible:
            reasons = "; ".join(f"branch {i}: {failures[0]}"
                                for i, (failures, _) in enumerate(branch_results))
            errors.append(f"{path}: {key} has no matching branch ({reasons})")
        elif key == "oneOf" and passed > 1:
            errors.append(f"{path}: oneOf matched {passed} branches, expected exactly one")
        elif (not passed or key == "oneOf") and possible:
            gaps.extend(detail for branch in possible for detail in branch)
            gaps.append(f"{path} ({location}/{key}): branch result is indeterminate")

    if "type" in schema:
        expected = schema["type"]
        expected = expected if isinstance(expected, list) else [expected]
        if not expected or any(not isinstance(kind, str) or kind not in TYPES for kind in expected):
            gaps.append(f"{path} ({location}/type): invalid type declaration")
        elif not any(matches_type(value, kind) for kind in expected):
            errors.append(f"{path}: expected {' or '.join(expected)}")
    if "enum" in schema:
        choices = schema["enum"]
        if not isinstance(choices, list) or not choices:
            gaps.append(f"{path} ({location}/enum): expected a nonempty value array")
        elif not any(json_equal(value, choice) for choice in choices):
            errors.append(f"{path}: value is outside enum")
    if "const" in schema and not json_equal(value, schema["const"]):
        errors.append(f"{path}: differs from const")
    for keyword, kind in (("minItems", list), ("maxItems", list), ("minLength", str), ("maxLength", str)):
        if keyword not in schema:
            continue
        bound = schema[keyword]
        if type(bound) is not int or bound < 0:
            gaps.append(f"{path} ({location}/{keyword}): expected a nonnegative integer")
        elif isinstance(value, kind) and (len(value) < bound if keyword.startswith("min") else len(value) > bound):
            errors.append(f"{path}: length {len(value)} violates {keyword} {bound}")
    if isinstance(value, list) and "items" in schema:
        rule = schema["items"]
        if not isinstance(rule, (dict, bool)):
            gaps.append(f"{path} ({location}/items): item schema is unsupported")
        else:
            for i, item in enumerate(value):
                descend(item, rule, f"{path}[{i}]", f"{location}/items")
    if not isinstance(value, dict):
        return errors, gaps
    required = schema.get("required", [])
    if not isinstance(required, list) or any(not isinstance(key, str) for key in required):
        gaps.append(f"{path} ({location}/required): expected an array of property names")
    else:
        errors.extend(f"{pointer(path, key)}: missing" for key in required if key not in value)
    properties = schema.get("properties", {})
    if not isinstance(properties, dict):
        gaps.append(f"{path} ({location}/properties): expected a property schema map")
        return errors, gaps
    for key, item in value.items():
        if key in properties:
            descend(item, properties[key], pointer(path, key), pointer(location + "/properties", key))
        elif "additionalProperties" in schema and "patternProperties" not in schema:
            descend(item, schema["additionalProperties"], pointer(path, key), location + "/additionalProperties")
    return errors, gaps
