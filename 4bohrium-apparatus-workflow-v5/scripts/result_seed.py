"""Project measured drawing results into recognized fields of a case contract."""

from result_contract import legacy_fields, local_ref, matches_type, validate


MISSING = object()
REVIEW_STATUSES = ("needs_review", "incomplete", "partial", "draft", "partial_success", "partially_complete")


def schema_for(contract):
    if isinstance(contract, list):
        return legacy_fields(contract)
    if not isinstance(contract, dict):
        return None
    for key in ("json_schema", "schema"):
        if isinstance(contract.get(key), dict):
            return schema_for(contract[key])
    for key in ("fields", "required_fields"):
        if key in contract:
            converted = legacy_fields(contract[key])
            return {**converted, **contract} if converted else None
    if set(contract) & {"type", "properties", "required", "$ref", "$schema", "allOf", "oneOf", "anyOf"}:
        return contract
    return legacy_fields(contract) if contract else None


def figure_facts(run):
    artifacts = run["artifacts"]
    facts = {"id": run["name"], "name": run["name"], "figure_id": run["name"],
             "artifacts": artifacts, "sources": run.get("sources", {}),
             "missing_formats": run.get("missing_formats", []), "problems": run.get("problems", []),
             "export_checks": {key: item["metrics"] for key, item in artifacts.items() if "metrics" in item}}
    if "evidence" in run:
        for key in ("elements", "data_mapping", "changes", "uncertainties"):
            if key in run["evidence"]:
                facts[key] = run["evidence"][key]
    for kind, artifact in artifacts.items():
        facts[kind] = artifact
        facts[f"{kind}_path"] = artifact["path"]
        facts[f"{kind}_sha256"] = artifact["sha256"]
    if "svg" in artifacts:
        facts["sha256"] = artifacts["svg"]["sha256"]
        facts["source_svg"] = artifacts["svg"]
        facts["editable_svg"] = artifacts["svg"]
    return facts


def draft_auto(case, runs, merged_evidence, delivery):
    contract = case.get("output_contract")
    schema = schema_for(contract)
    figures = [figure_facts(run) for run in runs.values()]
    facts = {"case_id": case["case_id"], "figures": figures}
    if len(delivery) == 1 and len(figures) == 1:
        facts.update(figures[0])
    facts["missing_formats"] = sorted({kind for figure in delivery.values() for kind in figure["missing_formats"]})
    facts["missing_exports"] = [kind for kind in facts["missing_formats"] if kind != "svg"]
    facts["missing_figures"] = [name for name, figure in delivery.items() if "svg" in figure["missing_formats"]]
    facts["delivery"] = delivery
    facts["case_evidence"] = merged_evidence
    facts["case_evidence_path"] = merged_evidence["path"]
    if len(figures) != 1:
        facts["evidence"] = merged_evidence
    by_name = {run["name"]: figure for run, figure in zip(runs.values(), figures, strict=True)}

    def project(rule, value, depth=0):
        if depth == 20 or rule is False:
            return MISSING
        if not isinstance(rule, dict):
            return value
        if "$ref" in rule:
            try:
                target, _ = local_ref(schema, rule["$ref"])
            except ValueError:
                return MISSING
            return project(target, value, depth + 1)
        types = rule.get("type", [])
        types = [types] if isinstance(types, str) else types
        if not isinstance(types, list):
            return MISSING
        if isinstance(value, dict) and "string" in types and "object" not in types and "path" in value:
            value = value["path"]
        if value is MISSING:
            return value
        if types and not any(t in {"object", "array", "string", "boolean", "integer", "number", "null"}
                             and matches_type(value, t) for t in types):
            return MISSING
        if isinstance(value, list) and "items" in rule:
            projected = [project(rule["items"], item, depth + 1) for item in value]
            return projected if all(item is not MISSING for item in projected) else MISSING
        fields = rule.get("properties")
        required = rule.get("required")
        if isinstance(required, list) and all(isinstance(key, str) for key in required):
            # Legacy field lists and required-only schemas often omit per-field types.
            fields = {**dict.fromkeys(required, {}), **(fields if isinstance(fields, dict) else {})}
        if isinstance(value, dict) and isinstance(fields, dict):
            result = {}
            for key, field in fields.items():
                candidate = value.get(key, MISSING)
                if key == "status" and depth == 0 and isinstance(field, dict):
                    allowed = field.get("enum", [])
                    if not isinstance(allowed, list):
                        allowed = []
                    candidate = next((status for status in REVIEW_STATUSES if status in allowed), MISSING)
                if candidate is MISSING and key in by_name and depth == 0:
                    candidate = by_name[key]
                projected = project(field, candidate, depth + 1)
                if projected is not MISSING:
                    result[key] = projected
            return result
        return value

    result = project(schema, facts) if isinstance(schema, dict) and schema.keys() & {"properties", "required", "$ref"} else {}
    if not isinstance(result, dict):
        result = {}
    result["case_id"] = case["case_id"]
    errors, gaps = validate(result, contract)
    return result, [*errors, *gaps]
