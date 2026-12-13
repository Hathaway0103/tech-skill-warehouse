"""Check that the delivered SVGs, source records and export reports agree."""

from pathlib import Path

from figure_io import digest, id_index, parse_png, parse_svg


def artifact_path(root, name):
    path = (root / name).resolve()
    if not path.is_relative_to(root) or not path.is_file() or not path.stat().st_size:
        raise ValueError(f"missing, empty or outside output directory: {name}")
    return path


def audit_formats(svg, report, formats, *, dpi=None, width=None, height=None):
    errors = report.get("errors", {})
    findings = {}
    for kind in formats:
        problems = [message for key, message in errors.items()
                    if key == kind or key.startswith(f"{kind}_")]
        product = report.get("outputs", {}).get(kind)
        if not product:
            findings[kind] = [*problems, f"missing {kind} in export report"]
            continue
        filename = product.get("file")
        if not filename or Path(filename).name != filename or Path(filename).suffix.lower() != f".{kind}":
            findings[kind] = [*problems, f"invalid {kind} filename in export report: {filename!r}"]
            continue
        try:
            path = artifact_path(svg.parent, filename)
            if digest(path) != product.get("sha256"):
                problems.append(f"{filename}: file differs from its export report")
            if kind == "png" and dpi is not None:
                measured = parse_png(path).get("dpi")
                if not measured or any(abs(value - dpi) > 0.1 for value in measured):
                    problems.append(f"{filename}: expected {dpi:g} dpi, found {measured}")
            if kind == "pdf" and (width is not None or height is not None):
                measured = product.get("size_mm")
                if not measured or any(expected is not None and abs(expected - actual) > 0.15
                                       for expected, actual in zip((width, height), measured, strict=True)):
                    problems.append(f"{filename}: expected page dimensions {(width, height)}, found {measured}")
        except (OSError, ValueError) as exc:
            problems.append(str(exc))
        if problems:
            findings[kind] = problems
    return findings


def audit_figure(svg, evidence, report, formats, *, dpi=None, width=None, height=None, format_findings=None):
    problems = []
    fingerprint = digest(svg)
    object_ids = id_index(parse_svg(svg.read_bytes()))
    for name, record in (("evidence", evidence), ("export report", report)):
        if record.get("source") != svg.name or record.get("sha256") != fingerprint:
            problems.append(f"{name} describes a different SVG version")

    sources = evidence.get("sources", {})
    for key, source in sources.items():
        if not source.get("file") or not source.get("locator"):
            problems.append(f"source {key}: missing file or locator")
    elements = evidence.get("elements", {})
    changes = evidence.get("changes", [])
    if not elements and not changes:
        problems.append("evidence lists no elements or edit operations")
    for key, element in elements.items():
        if key not in object_ids:
            problems.append(f"element {key}: missing from SVG")
        refs = element.get("refs", [])
        if (not refs and not element.get("decorative")) or any(ref not in sources for ref in refs):
            problems.append(f"element {key}: missing or unknown evidence reference")
    for index, change in enumerate(changes, 1):
        refs = change.get("refs", [])
        if not refs or any(ref not in sources for ref in refs):
            problems.append(f"change {index}: missing or unknown evidence reference")
    if changes and not any(change.get("changed") for change in changes):
        problems.append("edit record has no effective changes")
    if report.get("status") != "success":
        problems.append(f"export status {report.get('status')!r}: {report.get('errors', {})}")

    if format_findings is None:
        format_findings = audit_formats(svg, report, formats, dpi=dpi, width=width, height=height)
    problems.extend(message for findings in format_findings.values() for message in findings)
    return problems
