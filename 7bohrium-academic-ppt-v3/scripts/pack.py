"""Assemble an editable result draft from the case contract and existing artifacts."""
import argparse
import json
import os
from pathlib import Path
import re

from result_contract import json_equal, legacy_fields, local_ref, validate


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
    issues += [str(v) for p in load("evidence.json").get("pages",[]) for v in p.get("uncertainty",[])]
    render_path = Path(run.get("render_report","preview/render.json"))
    issues.extend(load(render_path).get("issues",[]))
    issues.extend(f"page {p['page']}: {p['issue']}" for p in load("page_content.json").get("problems",[]))
    for name in ("audit.json","verify.json","page_content.json","build_errors.json",render_path):
        if not (folder/name).is_file():
            issues.append(f"{name} unavailable")
    # the audit export element restates the render issues; keep one copy of each
    issues = list(dict.fromkeys(issues))
    warnings = []
    if "case_id" in run and not json_equal(run["case_id"],case["case_id"]):
        # The delivery contract wins; keep the plan-side value visible instead of failing the run.
        warnings.append(f"plan case_id {run['case_id']!r} differs from case {case['case_id']!r}; the result reports the case_id")
    issues.extend(warnings)
    deck = folder/"deck.pptx"
    if deck.is_file():
        from hashlib import sha256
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
    aliases = {"deck.pptx":{"presentation","deck","pptx","slides","slides_path","artifact_path","main_file","deck_path","presentation_path"},
               "evidence.json":{"evidence","page_evidence","page_map","trace","citation","evidence_path"},
               "changes.json":{"changes","version","version_record","diff","history"},
               str(render_path):{"render","render_report","preview_report"},
               str(render_path.parent/"slides.pdf"):{"preview","pdf","export","preview_path","pdf_path"}}
    props = schema.get("properties",{})
    required = schema.get("required",[])
    result, gaps, paths = {"case_id":case["case_id"]},[],[]
    for key in dict.fromkeys([*required,*props]):
        field = field_schema(schema_root,props.get(key,{}))
        token = re.sub(r"(?<!^)(?=[A-Z])","_",key).lower()
        description = field.get("description","") if isinstance(field,dict) else ""
        filename = next((p for p,names in aliases.items() if token in names),None)
        if not filename and description:
            filename = next((p for p in ("deck.pptx","changes.json","evidence.json","slides.pdf","render.json")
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
        elif token in {"uncertainty","uncertainties","limitations"}:
            records = list(dict.fromkeys(issues))
            result[key] = "\n".join(records) if isinstance(field,dict) and field.get("type")=="string" else records
        elif token in {"main_result","summary","result_summary"}:
            result[key] = f"文件共 {run.get('slide_count',0)} 页，其中占位页 {len(run.get('placeholders',[]))} 页。构建状态 {run.get('build','unknown')}，导出状态 {run.get('render','unknown')}。"
        elif token=="output_contract" and key in props:
            result[key] = contract
        elif key in required:
            result[key] = None
            gaps.append(f"{key}: needs case-specific value")
    errors,unknown = validate(result, contract)
    if (gaps or errors or unknown) and status=="completed":
        status="partial"
        for key in result:
            if key.lower() in {"status","run_status"}:
                result[key]=status
        errors,unknown = validate(result, contract)
    files_ok = all((out.parent/p).is_file() for p in paths) and not any(": missing " in gap for gap in gaps)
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
