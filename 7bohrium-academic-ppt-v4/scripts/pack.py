"""Assemble an editable result draft from the case contract and existing artifacts."""
import argparse
import json
import os
from pathlib import Path
import re

from hashlib import sha256
from zipfile import ZipFile, BadZipFile

from result_contract import json_equal, legacy_fields, local_ref, validate


def delivery_errors(result, base):
    """Check file-backed fields even when a bare field list imposes no type checks."""
    errors = []
    for key in ("editable_source", "export_artifact", "content_map", "compliance_checks"):
        if key not in result:
            continue
        value = result[key]
        if key in {"content_map", "compliance_checks"} and isinstance(value, (dict, list)) and value:
            continue
        if not isinstance(value, str) or not value.strip():
            errors.append(f"{key}: missing artifact")
            continue
        path = base / value
        if not path.is_file():
            errors.append(f"{key}: missing {value}")
            continue
        try:
            if key == "editable_source":
                with ZipFile(path) as deck:
                    if "ppt/presentation.xml" not in deck.namelist():
                        raise ValueError("missing PowerPoint presentation part")
            elif key == "export_artifact":
                with path.open("rb") as stream:
                    if not stream.read(1024).lstrip().startswith(b"%PDF-"):
                        raise ValueError("invalid PDF header")
                report = path.parent / "render.json"
                if report.is_file():
                    render = json.loads(report.read_text(encoding="utf-8-sig"))
                    if not isinstance(render, dict):
                        raise ValueError("invalid render.json")
                    if render.get("pdf_sha256") != sha256(path.read_bytes()).hexdigest():
                        raise ValueError("PDF differs from render.json")
                    source = result.get("editable_source")
                    if isinstance(source, str) and (base / source).is_file():
                        if render.get("pptx_sha256") != sha256((base / source).read_bytes()).hexdigest():
                            raise ValueError("PDF was exported from another presentation")
                    if render.get("deck_page_count") and render.get("page_count") != render["deck_page_count"]:
                        raise ValueError("PPTX and PDF page counts differ")
            else:
                data = json.loads(path.read_text(encoding="utf-8-sig"))
                if not isinstance(data, (dict, list)) or not data:
                    raise ValueError("expected a nonempty JSON record")
        except (OSError, ValueError, BadZipFile) as exc:
            errors.append(f"{key}: {exc}")
    if "exceptions" in result and not isinstance(result["exceptions"], (list, str)):
        errors.append("exceptions: supply a list or the text required by the case")
    return errors


def field_schema(root, node):
    """Find field descriptions for simple local references. Full validation still uses root."""
    seen = set()
    while isinstance(node,dict) and "$ref" in node:
        ref = node["$ref"]
        if not isinstance(ref,str) or ref in seen:
            break
        seen.add(ref)
        try:
            target, _ = local_ref(root,ref)
        except ValueError:
            break
        if not isinstance(target,dict):
            break
        node = {**target,**{k:v for k,v in node.items() if k!="$ref"}}
    return node


def arguments(parser):
    parser.add_argument("--case",type=Path,required=True)
    parser.add_argument("--folder",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)


def pack(case_file, folder, out):
    from deck import read,write
    case = read(case_file)
    def load(name):
        path = folder/name
        return read(path) if path.is_file() else {}
    run, audit, verification = (load(n) for n in ("run.json","audit.json","verify.json"))
    build_record = load("build_errors.json")
    issues = [f"page {e.get('page','?')} {e['where']}: {e['message']}" for e in build_record.get("errors",[])]
    issues.extend(f"page {n}: delivered as placeholder, not the planned page" for n in build_record.get("placeholders",[]))
    issues.extend(f"page {i['page']} {i['value']}: {i['state']} ({i['detail']})"
                  for i in verification.get("items",[]) if i["state"]!="match")
    issues.extend(x for e in audit.get("elements",[]) for x in e["gaps"])
    evidence = load("evidence.json")
    pages = evidence.get("pages", [])
    issues += [str(v) for p in pages for v in p.get("uncertainty",[])]
    if any("planned_seconds" in p for p in pages):
        times = [p.get("planned_seconds") for p in pages]
        if any(type(t) not in (int, float) or t < 0 for t in times):
            issues.append("Provide nonnegative planned_seconds for every slide")
        elif evidence.get("duration_minutes") is not None and sum(times) > float(evidence["duration_minutes"])*60:
            issues.append("Planned slide times exceed duration_minutes")
    render_path = Path(run.get("render_report","preview/render.json"))
    issues.extend(load(render_path).get("issues",[]))
    issues.extend(f"page {p['page']}: {p['issue']}" for p in load("page_content.json").get("problems",[]))
    for name in ("plan.used.json","changes.json","evidence.json","audit.json","verify.json","page_content.json","build_errors.json",render_path):
        if not (folder/name).is_file():
            issues.append(f"{name} unavailable")
    # the audit export element restates the render issues; keep one copy of each
    issues = list(dict.fromkeys(issues))
    warnings = []
    if "case_id" in run and not json_equal(run["case_id"],case["case_id"]):
        # The delivery contract wins; keep the plan-side value visible instead of failing the run.
        warnings.append(f"plan case_id {run['case_id']!r} differs from case {case['case_id']!r}; the result reports the case_id")
    issues.extend(warnings)
    deck = folder / "presentation.pptx"
    if not deck.is_file() and "deck_file" not in run and (folder / "deck.pptx").is_file():
        deck = folder / "deck.pptx"
    if deck.is_file():
        digest = sha256(deck.read_bytes()).hexdigest()
        for name, record, key in (("run.json",run,"deck_sha256"),("verify.json",verification,"deck_sha256"),
                                  ("page_content.json",load("page_content.json"),"deck_sha256"),
                                  (str(render_path),load(render_path),"pptx_sha256")):
            if record and record.get(key)!=digest:
                issues.append(f"{name} does not describe the current deck")
    if run.get("placeholders"):
        issues.append("Unfinished slides: "+", ".join(map(str,run["placeholders"])))
    status = "failed" if not deck.is_file() else ("partial" if issues or run.get("build")!="completed" or run.get("render")!="completed" else "completed")
    contract = case.get("output_contract")
    schema = contract
    if isinstance(schema,dict):
        schema = schema.get("json_schema",schema.get("schema",schema))
    if isinstance(schema, list):
        schema = legacy_fields(schema)
    elif isinstance(schema,dict) and ("fields" in schema or "required_fields" in schema):
        schema = legacy_fields(schema.get("fields",schema.get("required_fields")))
    elif isinstance(schema,dict) and schema and not schema.keys() & {"required","properties","$schema","type","$defs","$ref","allOf","oneOf","anyOf"}:
        schema = legacy_fields(schema)
    if not isinstance(schema,dict):
        schema = {}
    schema_root = schema
    schema = field_schema(schema_root,schema)
    aliases = {deck.name:{"editable_source","editable","presentation","deck","pptx","slides","slides_path","artifact_path","main_file","deck_path","presentation_path"},
               "audit.json":{"compliance_checks","compliance","audit","checks"},
               "evidence.json":{"content_map","evidence","page_evidence","page_map","trace","citation","evidence_path"},
               "changes.json":{"changes","version","version_record","diff","history"},
               str(render_path):{"render","render_report","preview_report"},
               str(render_path.parent/"slides.pdf"):{"export_artifact","export_path","preview","pdf","export","preview_path","pdf_path"}}
    props = schema.get("properties",{})
    required = schema.get("required",[])
    result, gaps, paths = {"case_id":case["case_id"]},[],[]
    exception_fields = {}
    for key in dict.fromkeys([*required,*props]):
        field = field_schema(schema_root,props.get(key,{}))
        token = re.sub(r"(?<!^)(?=[A-Z])","_",key).lower()
        description = field.get("description","") if isinstance(field,dict) else ""
        filename = next((p for p,names in aliases.items() if token in names),None)
        if not filename and description and token not in {"exceptions","uncertainty","uncertainties","limitations"}:
            filename = next((p for p in (deck.name,"changes.json","evidence.json","audit.json","slides.pdf","render.json")
                             if p in description.lower()),None)
            if filename in {"slides.pdf","render.json"}:
                filename = str(render_path.parent/filename)
        if key=="case_id":
            continue
        if filename:
            path = folder/filename
            if path.is_file():
                result[key] = Path(os.path.relpath(path,out.parent)).as_posix()
                paths.append(result[key])
            else:
                result[key] = None
                gaps.append(f"{key}: missing {filename}")
        elif token in {"status","run_status"}:
            result[key] = status
        elif token in {"exceptions","uncertainty","uncertainties","limitations"}:
            exception_fields[key] = isinstance(field,dict) and field.get("type")=="string"
            result[key] = []
        elif token in {"main_result","summary","result_summary"}:
            result[key] = f"文件共 {run.get('slide_count',0)} 页，其中占位页 {len(run.get('placeholders',[]))} 页。构建状态 {run.get('build','unknown')}，导出状态 {run.get('render','unknown')}。"
        elif token=="output_contract" and key in props:
            result[key] = contract
        elif key in required:
            result[key] = None
            gaps.append(f"{key}: needs case-specific value")
    file_errors = delivery_errors(result, out.parent)
    missing_keys = {gap.partition(":")[0] for gap in gaps}
    gaps.extend(error for error in file_errors if error.partition(":")[0] not in missing_keys)
    issues = list(dict.fromkeys([*issues,*gaps]))
    for key, as_text in exception_fields.items():
        result[key] = "\n".join(issues) if as_text else issues
    errors,unknown = validate(result, contract)
    if (gaps or errors or unknown) and status=="completed":
        status="partial"
        for key in result:
            if key.lower() in {"status","run_status"}:
                result[key]=status
        errors,unknown = validate(result, contract)
    files_ok = bool(paths) and not file_errors and all((out.parent/p).is_file() for p in paths)
    if any(": missing " in gap for gap in gaps):
        files_ok = False
    out.parent.mkdir(parents=True,exist_ok=True)
    write(out,result)
    write(folder/"pack_report.json",{"status":status,"gaps":gaps,"errors":errors,"unverified":unknown,
                                      "warnings":warnings,"uncertainty":issues,"files_ok":files_ok,"files_checked":paths})
    print(json.dumps({"status":status,"gaps":len(gaps),"files_ok":files_ok}))
    return 1 if status=="failed" else (2 if status!="completed" or gaps or errors or unknown else 0)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    arguments(parser)
    args=parser.parse_args()
    raise SystemExit(pack(args.case,args.folder,args.out))
