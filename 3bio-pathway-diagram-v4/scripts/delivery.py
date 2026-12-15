"""Identify uncertainties and assemble only fields backed by the current delivery."""

from figure_io import digest


def audit(ev):
    report = {key: [] for key in ("unverified", "missing_evidence", "contradictions", "suggestions")}

    def add(category, key, issue, affects, action):
        report[category].append(dict(id=key, issue=issue, affects=affects, action=action))

    conflicts = ev.get("conflicts", [])
    conflict_ids = {item["id"] for item in conflicts}
    for item in conflicts:
        add("contradictions", item["id"], item["issue"], "实体或关系", "对照来源修正后重新绘制")
    for key, node in ev.get("entities", {}).items():
        if not node.get("canonical_id") and node.get("normalized_type") not in {
            "process",
            "phenotype",
            "compartment",
        }:
            add(
                "unverified", key, "no canonical_id", "实体身份", "核对来源的标准标识，未报告则记录不确定性"
            )
        location = node.get("parent") or node.get("membrane")
        if location and not node.get("allowed_regions"):
            add(
                "suggestions",
                key,
                "allowed_regions not declared",
                "定位",
                "核对原文是否限定区室，勿推测限制",
            )
        elif (
            key not in conflict_ids
            and isinstance(node.get("allowed_regions"), list)
            and location not in node["allowed_regions"]
        ):
            add("contradictions", key, "location outside allowed regions", "定位", "核对原文和区室 ID")
    for key, edge in ev.get("relationships", {}).items():
        if edge.get("certainty") == "proposed":
            add("unverified", key, "proposed relationship", "证据强度", "保留假说标记，勿表述为已证实")
    sources = ev.get("sources", {})
    for key, item in ev.get("elements", {}).items():
        if not item.get("decorative") and (
            not item.get("refs") or any(r not in sources for r in item["refs"])
        ):
            add("missing_evidence", key, "missing or unknown refs", "来源", "补充可定位的材料引用")
    for key, src in sources.items():
        locator = src.get("locator")
        if src.get("locator_issue") or not locator or (isinstance(locator, str) and not locator.strip()):
            add(
                "missing_evidence",
                key,
                src.get("locator_issue", "missing source locator"),
                "证据定位",
                "提供页码、段落、行号或原文",
            )
    for message in ev.get("warnings", []):
        if any(message.endswith(item["issue"]) for item in conflicts):
            continue
        if any(
            src.get("locator_issue") and message.endswith(src["locator_issue"]) for src in sources.values()
        ):
            continue
        key, _, rest = message.partition(": ")
        if key in ev.get("panels", {}):
            local = rest.split(": ")[0]
            key = ev["panels"][key]["id_map"].get(local, key)
        category = "contradictions" if "distinct entity types" in message else "suggestions"
        add(
            category, key if rest else "figure", message, "图稿复核", "对照对象和来源核实提示，记录处理结果"
        )
    return report


def required_fields(contract):
    if isinstance(contract, dict):
        contract = contract.get("json_schema", contract.get("schema", contract))
    if isinstance(contract, list):
        for field in contract:
            if isinstance(field, str):
                yield field
            elif field.get("required", True):
                yield field.get("name") or field["field"]
    elif isinstance(contract, dict):
        yield from required_fields(contract.get("required", []))
        for key in ("fields", "properties", "required_fields"):
            if isinstance(contract.get(key), list):
                yield from required_fields(contract[key])
        for branch in contract.get("allOf", []):
            yield from required_fields(branch)
        if not set(contract).intersection(
            {
                "type",
                "schema",
                "fields",
                "properties",
                "required_fields",
                "required",
                "$schema",
                "$ref",
                "$defs",
                "definitions",
                "anyOf",
                "oneOf",
                "allOf",
                "additionalProperties",
            }
        ):
            for name, field in contract.items():
                if not isinstance(field, dict) or field.get("required", True):
                    yield name


def assemble(args, load):
    case = load(args.case)
    ev = load(args.evidence)
    if ev.get("sha256") != digest(args.svg):
        raise ValueError("SVG does not match evidence sha256, use the matching build or edit record")
    issues = audit(ev)
    if args.audit and load(args.audit) != issues:
        raise ValueError("audit differs from current evidence, regenerate the audit")
    uncertain = list(ev.get("uncertainties", []))
    for category in ("contradictions", "missing_evidence", "unverified"):
        uncertain.extend(issues[category])
    # Hypotheses and missing optional identifiers are review notes, not missing deliverables.
    contract = case.get("output_contract", {})
    schema = (
        contract.get("json_schema", contract.get("schema", contract)) if isinstance(contract, dict) else {}
    )
    props = schema.get("properties") if isinstance(schema, dict) else None
    status_spec = props.get("status", {}) if isinstance(props, dict) else {}
    choices = status_spec.get("enum", []) if isinstance(status_spec, dict) else []
    complete = "completed" if "completed" in choices and "success" not in choices else "success"
    status = "partial" if issues["contradictions"] or issues["missing_evidence"] else complete
    known = dict(
        case_id=case["case_id"],
        svg=str(args.svg),
        figure=str(args.svg),
        evidence=str(args.evidence),
        sources=ev.get("sources"),
        uncertainties=uncertain,
    )
    if "changes" in ev:
        known["changes"] = ev["changes"]
    if "data_mapping" in ev:
        known["data_mapping"] = ev["data_mapping"]
    if args.audit:
        known["audit"] = str(args.audit)
    if args.export:
        receipt = load(args.export)
        if receipt.get("sha256") != ev["sha256"]:
            raise ValueError("export receipt and SVG do not match")
        known["export"] = str(args.export)
        for kind, entry in receipt["outputs"].items():
            path = args.export.parent / entry["file"]
            if path.resolve() == args.out.resolve():
                raise ValueError("result must not overwrite exported files")
            if path.resolve().parent != args.export.parent.resolve() or digest(path) != entry["sha256"]:
                raise ValueError(f"{kind} differs from the export receipt")
            known[kind] = str(path)
        if receipt["status"] != "success" or set(receipt.get("requested", [])) - receipt["outputs"].keys():
            status = "partial"
            uncertain.append(
                dict(
                    id="export",
                    errors=receipt.get("errors", {}),
                    missing=sorted(set(receipt.get("requested", [])) - receipt["outputs"].keys()),
                )
            )
    known["status"] = status
    if isinstance(props, dict):
        for field in ("changes", "uncertainties", "data_mapping"):
            rule = props.get(field, {})
            if not isinstance(rule, dict) or field not in known:
                continue
            if rule.get("type") == "string" and field in {"changes", "data_mapping"}:
                known[field] = str(args.evidence)
            if (
                rule.get("type") == "array"
                and field == "uncertainties"
                and isinstance(rule.get("items"), dict)
                and rule["items"].get("type") == "string"
            ):
                known[field] = [
                    f"{v.get('id', 'figure')}: {v['issue']}"
                    if isinstance(v, dict) and "issue" in v
                    else str(v)
                    for v in uncertain
                ]
    required = list(dict.fromkeys(["case_id", *required_fields(case.get("output_contract", {}))]))
    result = {key: known.get(key) for key in required}
    missing = [key for key in required if result[key] is None]
    if missing:
        result["_unfilled"] = missing
        if "status" in result:
            result["status"] = "partial"
    return case, result
