"""Run a drawing job and populate a case-specific result draft from observed files."""

import json
import re
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

from delivery import artifact_path, audit_figure, audit_formats
from figure_io import digest, export, patch_svg
from figure_model import build
from result_contract import local_ref, pointer, validate
from workflow import compile_workflow


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_record(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as stream:
        pending = Path(stream.name)
        try:
            json.dump(payload, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
            stream.close()
            pending.replace(path)
        finally:
            stream.close()
            pending.unlink(missing_ok=True)


def file_record(path):
    return {"path": path.name, "sha256": digest(path), "bytes": path.stat().st_size}


def fullcase(args, checkpoint=None):
    spec = load(args.spec)
    if not isinstance(spec, dict):
        raise ValueError("spec must be a JSON object; for edits supply sources and operations")
    if "source_svg" in spec:
        path = spec["source_svg"]
        if not isinstance(path, str) or not path.strip():
            raise ValueError("source_svg must name the original SVG")
        original = (args.spec.parent / path).resolve()
        if args.source and args.source.resolve() != original:
            raise ValueError("source_svg and --source refer to different originals")
        args.source = original
    name = args.name or args.spec.stem
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", name) or name.endswith("."):
        raise ValueError("--name must be a portable filename stem")
    if args.source and args.mode not in {"auto", "edit"}:
        raise ValueError("--source applies to an SVG edit")
    mode = args.mode
    if mode == "auto":
        mode = "edit" if args.source else "workflow" if "components" in spec else "build"
    if (mode == "edit" or "operations" in spec) and not args.source:
        raise ValueError("edit needs --source or source_svg pointing to the original SVG")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    run_path = output / f"{name}.run.json"
    formats = list(dict.fromkeys(kind.strip().lower() for kind in args.formats.split(",")))
    if set(formats) - {"pdf", "png", "tiff", "eps"}:
        raise ValueError("formats must be chosen from pdf,png,tiff,eps")
    prior = load(run_path) if run_path.exists() else {}
    candidates = {f"{name}.{ext}" for ext in ("svg", "evidence.json", "export.json", "pdf", "png", "tiff", "eps")}
    previous_files = {**prior.get("artifacts", {}), **prior.get("rejected_exports", {})}
    owned = {item["path"]: item["sha256"] for item in previous_files.values() if item["path"] in candidates}
    protected = {args.spec.resolve()}
    for chart in spec.get("charts", []):
        protected.add((args.spec.parent / chart["file"]).resolve())
    if args.source:
        protected.add(args.source.resolve())
    if run_path.resolve() in protected:
        raise ValueError("run record overlaps an input file")
    for filename in candidates:
        target = output / filename
        if target.resolve() in protected or target.is_symlink():
            raise ValueError(f"generated file overlaps an input or symlink: {filename}")
        if target.exists() and (not target.is_file() or digest(target) != owned.get(filename)):
            raise ValueError(f"existing untracked file {filename}; use a new --name or output directory")

    with TemporaryDirectory(prefix="figure-run-", dir=output) as temporary:
        work = Path(temporary)
        base = work / name
        svg = work / f"{name}.svg"
        if mode == "workflow":
            expanded, warnings = compile_workflow(spec)
            evidence = build(expanded, args.spec.parent, svg)
            evidence["warnings"].extend(warnings)
        elif mode == "edit":
            evidence = patch_svg(args.source, spec, svg)
        else:
            evidence = build(spec, args.spec.parent, svg)
        evidence_file = work / f"{name}.evidence.json"
        write_record(evidence_file, evidence)

        # Publish the source and a checkpoint before invoking an optional renderer.
        record = {"name": name, "mode": mode, "status": "partial", "requested_formats": formats,
                  "missing_formats": formats, "artifacts": {"svg": file_record(svg), "evidence": file_record(evidence_file)},
                  "sources": evidence.get("sources", {}), "warnings": evidence.get("warnings", []),
                  "uncertainties": evidence.get("uncertainties", []), "problems": ["export pending"]}
        for path in (svg, evidence_file):
            path.replace(output / path.name)
        for filename in owned.keys() - {svg.name, evidence_file.name}:
            (output / filename).unlink(missing_ok=True)
        write_record(run_path, record)
        if checkpoint:
            checkpoint(run_path)

        svg = output / svg.name
        try:
            report = export(svg, base, formats, args.dpi, args.require_embedded_fonts,
                            expected_fonts=args.expect_font, require_rgb=args.require_rgb, flatten_rgb=args.flatten_rgb)
        except (OSError, ValueError, RuntimeError) as exc:
            report = {"source": svg.name, "sha256": digest(svg), "requested": formats,
                      "status": "failed", "outputs": {}, "errors": {"export": str(exc)}}
        for kind, product in report["outputs"].items():
            path = work / product["file"]
            path.replace(output / path.name)
            record["artifacts"][kind] = {**file_record(output / path.name), "metrics": product}
        report_path = output / f"{name}.export.json"
        write_record(report_path, report)
        record["artifacts"]["export_report"] = file_record(report_path)
        findings = audit_formats(svg, report, formats, dpi=args.dpi, width=args.width_mm, height=args.height_mm)
        problems = audit_figure(svg, evidence, report, formats, format_findings=findings)
        rejected = {kind: record["artifacts"].pop(kind) for kind in findings if kind in record["artifacts"]}
        record.update(status="partial" if problems else "rendered", problems=problems, missing_formats=list(findings),
                      rejected_exports=rejected, format_problems=findings)
        write_record(run_path, record)
    return run_path, problems


def verified_runs(root, records):
    runs = {}
    for path in records:
        if path.resolve().parent != root:
            raise ValueError(f"run record must be beside the result draft: {path}")
        record = load(path)
        if record["name"] in runs:
            raise ValueError(f"duplicate run name {record['name']}")
        for product in record["artifacts"].values():
            target = artifact_path(root, product["path"])
            if digest(target) != product["sha256"]:
                raise ValueError(f"{product['path']}: rerun or refresh stale artifact record")
        record["evidence"] = load(artifact_path(root, record["artifacts"]["evidence"]["path"]))
        runs[record["name"]] = record
    return runs


def draft_result(case, template, root, records):
    if not isinstance(template, dict):
        raise ValueError("result template must be a JSON object")
    if "case_id" not in case:
        raise ValueError("case.json does not contain case_id")
    runs = verified_runs(root, records)

    gaps = []
    missing = object()

    def fill(value, where):
        if isinstance(value, dict):
            if set(value) == {"$from"}:
                try:
                    resolved, _ = local_ref({"runs": runs}, value["$from"])
                    return resolved
                except ValueError:
                    gaps.append(f"{where}: unavailable binding {value['$from']!r}")
                    return missing
            return {key: resolved for key, child in value.items()
                    if (resolved := fill(child, pointer(where, key))) is not missing}
        if isinstance(value, list):
            return [resolved for index, child in enumerate(value)
                    if (resolved := fill(child, pointer(where, index))) is not missing]
        return value

    result = fill(template, "$")
    result["case_id"] = case["case_id"]
    problems, unverified = validate(result, case.get("output_contract"))
    return result, [*gaps, *problems, *unverified]
