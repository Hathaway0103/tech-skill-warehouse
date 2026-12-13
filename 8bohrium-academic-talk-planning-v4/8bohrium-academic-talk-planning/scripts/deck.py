"""Inspect slides, compile an evidence plan, and scaffold or check a case result."""
import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

try:
    import pptx
    from pptx import Presentation
    from pptx.util import Inches
    HAVE_PPTX = True
except ImportError:  # still audit the plan and write the speaker guide without it
    pptx = Presentation = Inches = None
    HAVE_PPTX = False

from objects import (
    describe, insert, overflow, revise, sha, shown_text, text_into, visual_count,
)
from staging import staging_directory
from talk import audit, page_type, speaker_guide
from verify_claims import needs_review, verify
from plan_scaffold import scaffold


PAGE_PREFIX = re.compile(r"^slide (\d+)")


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False)+"\n", encoding="utf-8")


def page_of(message):
    match = PAGE_PREFIX.match(message)
    return int(match.group(1)) if match else None


class Report:
    """Every fault a build meets, kept instead of raised.

    The earlier build raised on the first bad field, so a skeleton needing twelve fixes
    took twelve runs and a single bad page deleted the whole output directory.
    """

    def __init__(self, case_id=None):
        self.case_id = case_id
        self.errors = []
        self.warnings = []
        self.pages = []
        self.written = False
        self.deck_written = False

    def error(self, message, page=None):
        self.errors.append({"page": page if page is not None else page_of(message),
                            "message": message})
        return None

    def warn(self, message, page=None):
        self.warnings.append({"page": page if page is not None else page_of(message),
                              "message": message})
        return None

    @property
    def status(self):
        if self.deck_written:
            return "partial" if self.errors else "completed"
        return "outline" if self.written else "failed"

    def as_dict(self):
        return {"case_id": self.case_id, "status": self.status,
                "errors": self.errors, "warnings": self.warnings, "pages": self.pages}

    def write(self, stage, plan_path=None, plan_sha=None):
        write(stage / "build_errors.json", self.as_dict())
        run_file = stage / "run.json"
        if run_file.is_file():
            run = read(run_file)
            write(run_file, {**run, "build": self.status,
                             "plan": str(plan_path) if plan_path else run.get("plan"),
                             "plan_sha256": plan_sha or run.get("plan_sha256"),
                             "error_count": len(self.errors),
                             "warning_count": len(self.warnings)})


def stabilize(path):
    """Rewrite the package with fixed member stamps so the same plan yields the same bytes.

    python-pptx writes the current time into every zip header, which made deck_sha256 and
    every record that quotes it differ between two identical builds.
    """
    with ZipFile(path) as source:
        members = [(info.filename, source.read(info.filename)) for info in source.infolist()]
    with ZipFile(path, "w", ZIP_DEFLATED) as target:
        for name, data in members:
            info = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = ZIP_DEFLATED
            info.external_attr = 0o600 << 16
            target.writestr(info, data)


def snapshot(slide):
    notes = slide.notes_slide.notes_text_frame if slide.has_notes_slide else None
    return {"layout": slide.slide_layout.name, "objects": [describe(s) for s in slide.shapes],
            "notes": notes.text if notes is not None else ""}


def inspect(deck):
    prs = Presentation(deck)
    layouts = []
    for mi, master in enumerate(prs.slide_masters):
        for li, layout in enumerate(master.slide_layouts):
            layouts.append({"master": mi, "layout": li, "name": layout.name,
                            "slots": [describe(s) for s in layout.placeholders]})
    return {"size_inches": [v/914400 for v in (prs.slide_width,prs.slide_height)],
            "layouts": layouts, "slides": [snapshot(s) for s in prs.slides]}


def diff(old, new):
    a = {s["id"]: s for s in old.get("objects", [])}
    b = {s["id"]: s for s in new.get("objects", [])}
    changed = [{"id": i, "before": a.get(i), "after": b.get(i)}
               for i in sorted(a.keys() | b.keys()) if a.get(i) != b.get(i)]
    return {"object_changes": changed, "notes_changed": old.get("notes", "") != new.get("notes", ""),
            "notes_before": old.get("notes", ""), "notes_after": new["notes"]}


def sources(plan, base, report):
    result = {}
    spec_map = plan.get("sources")
    if not isinstance(spec_map, dict):
        report.error("plan: sources must be an object keyed by source ID")
        return result
    for key, spec in spec_map.items():
        try:
            path = (base / spec["file"]).resolve()
            digest = sha(path.read_bytes())
            if "sha256" in spec and spec["sha256"] != digest:
                report.error(f"plan: source {key} changed since the plan recorded its sha256")
            if not str(spec.get("locator", "")).strip():
                report.error(f"plan: source {key} needs a page, section, figure or row range")
            result[key] = {**spec, "file": str(path), "sha256": digest}
        except (KeyError, OSError, AttributeError, TypeError) as exc:
            report.error(f"plan: source {key} is unusable ({type(exc).__name__}: {exc})")
    return result


def numeric_checks(pages, refs, report):
    checks = []
    for number, page in enumerate(pages, 1):
        try:
            checks.extend(verify({"slides": [page]}, refs))
        except Exception as exc:
            report.error(f"numeric checks unavailable ({type(exc).__name__}: {exc})", number)
            checks.append([])
    return checks


def select_refs(obj, known, report, location, fallback=None):
    refs = obj.get("refs", fallback)
    if not isinstance(refs, list) or not refs:
        report.error(f"{location}: missing source references")
        return []
    unknown = [ref for ref in refs if not isinstance(ref, str) or ref not in known]
    if unknown:
        report.error(f"{location}: unknown source IDs {unknown}")
    return list(dict.fromkeys(ref for ref in refs if isinstance(ref, str) and ref in known))


def index(value, length, label):
    if type(value) is not int or not 0 <= value < length:
        raise ValueError(f"{label} index out of range: {value}")
    return value


def body_frame(slide):
    """An empty non-title placeholder, which is where a body sentence belongs."""
    for shape in slide.placeholders:
        if shape.placeholder_format.idx == 0 or not shape.has_text_frame:
            continue
        if not shape.text_frame.text.strip():
            return shape.text_frame
    return None


def place_claim(slide, page, size):
    """Put text on a page that would otherwise render blank. Returns the frame used."""
    text = (page.get("claim") or page.get("role") or "").strip()
    if not text:
        return None
    frame = body_frame(slide)
    if frame is None:
        box = [int(size[0]*0.08), int(size[1]*0.26), int(size[0]*0.84), int(size[1]*0.5)]
        frame = slide.shapes.add_textbox(*box).text_frame
    text_into(frame, text, {"pt": 20})
    return frame


def compose(plan, pages, base, stage, report, delivery, refs, checks):
    """Build deck.pptx and return its geometry, digest and per-page records."""
    if plan.get("template") and plan.get("starting_deck"):
        report.error("plan: template and starting_deck are both set; editing the starting deck "
                     "and ignoring the template")
    raw = plan.get("starting_deck") or plan.get("template")
    path = None
    if raw:
        path = (base / raw).resolve()
        if not path.is_file():
            report.error(f"plan: {path.name} does not exist; the deck starts as a blank 16:9 deck")
            path = None
    source_hash = sha(path.read_bytes()) if path else None
    if "base_sha256" in plan and source_hash != plan["base_sha256"]:
        report.error("plan: base_sha256 does not match the file on disk")
    if path is None:
        prs = Presentation()
        prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
        originals = []
    else:
        prs = Presentation(path)
        originals = list(prs.slides)
    before = [snapshot(s) for s in originals] if plan.get("starting_deck") else []
    size = (prs.slide_width, prs.slide_height)
    existing = [p["existing"] for p in pages if isinstance(p, dict) and "existing" in p]
    if path is not None and plan.get("starting_deck"):
        drop = plan.get("drop") or []
        if not isinstance(drop, list):
            report.error("plan: drop must be a list of starting page numbers")
            drop = []
        selected = existing + drop
        if any(type(i) is not int for i in selected) or sorted(selected) != list(range(1, len(originals)+1)):
            report.error("plan: list each starting page exactly once as existing or drop")
    elif existing:
        report.error("plan: existing pages need a starting_deck")
    page_records, changes, kept, kept_pages = [], [], [], []
    used_originals = set()
    for n, page in enumerate(pages, 1):
        if not isinstance(page, dict):
            report.error("plan: expected a page object", n)
            continue
        try:
            layout_role = page_type(page)
            scholarly = layout_role == "content" or bool(page.get("claim"))
            page_refs = (select_refs(page, refs, report, f"slide {n}", None)
                         if scholarly or page.get("refs") else [])
            for field in (("role", "claim") if scholarly else ("role",)):
                if not str(page.get(field, "")).strip():
                    report.error(f"slide {n}: missing {field}", n)
            orig = page.get("existing")
            old = {}
            if orig is not None:
                if type(orig) is not int or not 1 <= orig <= len(originals):
                    raise ValueError(f"starting page {orig} is out of range")
                if orig in used_originals:
                    raise ValueError(f"starting page {orig} was already used")
                used_originals.add(orig)
                slide = originals[orig-1]
                old = before[orig-1]
            else:
                mi = index(page.get("master", 0), len(prs.slide_masters), "master")
                layouts = prs.slide_masters[mi].slide_layouts
                if page.get("layout") is None:
                    raise ValueError("a new page needs a layout index; run inspect on the template to list layouts")
                slide = prs.slides.add_slide(layouts[index(page["layout"], len(layouts), "layout")])
                if page.get("edits"):
                    raise ValueError("edits require an existing page")
            bindings = []
            occupied = set()
            for link in page.get("links", []):
                shape = next((s for s in slide.shapes if s.shape_id == link.get("id")), None)
                if shape is None:
                    raise ValueError(f"source link targets missing object {link.get('id')}")
                bindings.append({"object_id": shape.shape_id, "name": shape.name, "kind": "retained",
                                 "refs": select_refs(link, refs, report, f"slide {n}.link"), "detail": link.get("detail", "")})
            for item in page.get("edits", []):
                rec = revise(slide, item, base)
                bindings.append({**rec, "refs": select_refs(item, refs, report, f"slide {n}.edit", page_refs)})
            for item in page.get("objects", []):
                if "slot" in item:
                    if item["slot"] in occupied:
                        raise ValueError(f"duplicate slot {item['slot']}")
                    occupied.add(item["slot"])
                rec = insert(slide, item, base, size)
                item_refs = (select_refs(item, refs, report, f"slide {n}.object", page_refs)
                             if item.get("refs") or page_refs or item["kind"] != "text" else [])
                bindings.append({**rec, "refs": item_refs})
            page_refs = list(dict.fromkeys([*page_refs, *(key for b in bindings for key in b["refs"])]))
            if page.get("notes"):
                if not str(page["notes"]).strip():
                    raise ValueError("empty speaker notes")
                locations = [f"[{key}] {Path(refs[key]['file']).name} · {refs[key].get('locator') or '定位待补'}"
                             for key in page_refs if key in refs]
                frame = slide.notes_slide.notes_text_frame
                if frame is None:
                    raise ValueError("notes master has no BODY placeholder")
                timed = delivery["pages"][n-1] if delivery and n-1 < len(delivery["pages"]) else None
                notes = timed["spoken_text"] if timed is not None else str(page["notes"]).rstrip()
                frame.text = "\n\n".join(filter(None, (notes, "\n".join(locations))))
            elif scholarly and not old.get("notes"):
                report.error(f"slide {n}: provide speaker notes for this slide", n)
            text = shown_text(slide)
            visuals = visual_count(slide)
            if not text and not visuals:
                if place_claim(slide, page, size) is not None:
                    report.warn(f"slide {n}: page was blank, the claim was placed as visible text", n)
                    text = shown_text(slide)
                else:
                    raise ValueError("page shows no text and no object")
            elif not text:
                report.warn(f"slide {n}: no readable text, only {visuals} object(s); add a title or claim line", n)
            spilled = [o for o in (overflow(s) for s in slide.shapes) if o and o["ratio"] and o["ratio"] > 1.0]
            for estimate in spilled[:3]:
                report.warn(f"slide {n}: object {estimate['object_id']} wants {estimate['needed_inches']}in "
                            f"for {estimate['lines']} lines in a {estimate['box_inches']}in box "
                            f"(x{estimate['ratio']}); autofit shrinks it, cutting text reads better", n)
            fresh = snapshot(slide)
            page_records.append({"page": n, "starting_page": orig, "role": page.get("role"),
                                 "page_type": layout_role, "claim": page.get("claim"),
                                 "deck_slide": len(kept) + 1,
                                 "layout": fresh["layout"], "refs": page_refs, "bindings": bindings,
                                 "notes": fresh["notes"], "uncertainty": page.get("uncertainty", []),
                                 "visible_text_chars": len(text), "objects": len(slide.shapes),
                                 "numeric_checks": checks[n-1]})
            changes.append({"page": n, "starting_page": orig, "deck_slide": len(kept) + 1,
                            "reason": page.get("reason", page.get("role")),
                            **diff(old, fresh)})
            kept.append(slide)
            kept_pages.append(page)
        except Exception as exc:
            report.error(f"{type(exc).__name__}: {exc}", n)
    report.pages = [{"page": p["page"], "visible_text_chars": p["visible_text_chars"],
                     "objects": p["objects"]} for p in page_records]
    if not kept:
        report.error("plan: no page could be built, so deck.pptx was not written")
        return size, None, page_records, changes, source_hash, path
    for slide, page in zip(kept, kept_pages):
        start = page.get("existing")
        if start is None or any(page.get(k) for k in ("edits", "objects", "notes")):
            continue
        if 1 <= start <= len(before) and snapshot(slide) != before[start-1]:
            report.error("an untargeted page changed; inspect shared chart or other reused parts", start)
    ids = prs.slides._sldIdLst
    by_id = {x.id: x for x in ids}
    keep = [by_id[s.slide_id] for s in kept]
    for elem in list(ids):
        if elem not in keep:
            prs.part.drop_rel(elem.rId)
        ids.remove(elem)
    for elem in keep:
        ids.append(elem)
    pptfile = stage / "deck.pptx"
    prs.save(pptfile)
    stabilize(pptfile)
    with ZipFile(pptfile) as z:
        if z.testzip():
            report.error("deck.pptx is corrupt: a zip member failed its checksum")
    reopened = Presentation(pptfile)
    if len(reopened.slides) != len(kept):
        report.error(f"deck.pptx reopened with {len(reopened.slides)} pages instead of {len(kept)}")
    for slide, expected in zip(reopened.slides, kept):
        if snapshot(slide) != snapshot(expected):
            report.error(f"page {expected.slide_id} changed on save/reopen")
    report.deck_written = True
    return size, sha(pptfile.read_bytes()), page_records, changes, source_hash, path


def process(plan, base, stage, report):
    """Write the deck and its records into ``stage``; faults are collected, never raised."""
    report.case_id = plan.get("case_id")
    pages = plan.get("slides")
    if not isinstance(pages, list) or not pages:
        report.error("plan: slides must be a nonempty list of pages")
        pages = []
    declared = plan.get("slide_count")
    if declared is not None and declared != len(pages):
        report.error(f"plan: slide_count is {declared} but {len(pages)} pages are planned")
    delivery, timing = audit(plan) if isinstance(plan.get("briefing"), dict) else (None, [])
    for message in timing:
        report.error(f"plan: {message}", page_of(message))
    refs = sources(plan, base, report)
    checks = numeric_checks(pages, refs, report)
    size, digest, page_records, changes, source_hash, path = None, None, [], [], None, None
    if not HAVE_PPTX:
        report.error("environment: python-pptx is not installed, so deck.pptx was not written; "
                     "the timing, evidence and speaker guide below are still complete")
    elif pages:
        size, digest, page_records, changes, source_hash, path = compose(
            plan, pages, base, stage, report, delivery, refs, checks)
    if size is None:
        size = (Inches(13.333) if Inches else 12192000, Inches(7.5) if Inches else 6858000)
    by_page = {p["page"]: p for p in page_records}
    evidence = {"case_id": plan.get("case_id"), "audience": plan.get("audience"), "sources": refs,
                "pages": page_records, "deck_sha256": digest, "deck_written": digest is not None,
                "skipped_pages": [n for n in range(1, len(pages)+1) if n not in by_page]}
    if delivery is not None:
        evidence["duration_seconds"] = delivery["duration_seconds"]
        evidence["duration_minutes"] = delivery["duration_seconds"] / 60
    elif plan.get("duration_minutes") is not None:
        evidence["duration_minutes"] = plan["duration_minutes"]
    write(stage/"evidence.json", evidence)
    report.written = True
    if delivery is not None:
        for warning in delivery["warnings"]:
            report.error(warning)
        for n, page in enumerate(delivery["pages"], 1):
            page["numeric_checks"] = checks[n-1]
            page["deck_slide"] = by_page[n]["deck_slide"] if n in by_page else None
            if n in by_page:
                page["refs"] = by_page[n]["refs"]
        delivery["deck_sha256"] = digest
        delivery["sources"] = refs
        write(stage/"talk.json", delivery)
        (stage/"speaker-guide.md").write_text(speaker_guide(delivery, refs), encoding="utf-8")
    template_parts = []
    deck_file = stage / "deck.pptx"
    if path and deck_file.is_file():
        with ZipFile(path) as old_zip, ZipFile(deck_file) as new_zip:
            for part in sorted(old_zip.namelist()):
                if part.startswith(("ppt/slideMasters/", "ppt/slideLayouts/", "ppt/theme/")):
                    old_hash = sha(old_zip.read(part))
                    new_hash = sha(new_zip.read(part)) if part in new_zip.namelist() else None
                    template_parts.append({"part": part, "before": old_hash, "after": new_hash})
    write(stage/"changes.json", {"base_file": str(path) if path else None, "base_sha256": source_hash,
          "deck_sha256": digest, "dropped_starting_pages": plan.get("drop", []),
          "skipped_pages": evidence["skipped_pages"],
          "template_parts": template_parts, "pages": changes})
    write(stage/"run.json", {"case_id": plan.get("case_id"), "build": "pending", "render": "pending",
          "utc": datetime.now(timezone.utc).isoformat(),
          "python_pptx": getattr(pptx, "__version__", None),
          "slide_count": len(page_records), "planned_pages": len(pages),
          "size_inches": [v/914400 for v in size], "deck_sha256": digest})
    return evidence


def resolve_files(obj, base):
    if isinstance(obj, list):
        for item in obj:
            resolve_files(item, base)
    elif isinstance(obj, dict):
        for key, value in obj.items():
            if key in {"starting_deck","template","file","csv"} and isinstance(value,str):
                obj[key] = str((base/value).resolve())
            else:
                resolve_files(value, base)


def build(plan_path, output, starting_deck=None):
    """Build one version. The output directory exists afterwards whatever went wrong."""
    if output.exists():
        raise FileExistsError(f"choose a new version directory: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    report = Report()
    plugin = {}
    with staging_directory(output.parent) as stage:
        try:
            plan = read(plan_path)
            if not isinstance(plan, dict):
                raise ValueError("the plan must be a JSON object")
            if starting_deck is not None:
                plan["starting_deck"] = str(starting_deck.resolve())
            process(plan, plan_path.resolve().parent, stage, report)
            resolve_files(plan, plan_path.resolve().parent)
            write(stage/"plan.used.json", plan)
        except Exception as exc:
            report.error(f"build: {type(exc).__name__}: {exc}")
        report.write(stage, plan_path.resolve(), sha(plan_path.read_bytes()) if plan_path.is_file() else None)
        plugin = report.as_dict()
        stage.rename(output)
    return plugin


def scaffold_result(case, draft_path, artifacts):
    from result_contract import scaffold

    draft, notes = scaffold(read(case))
    inventory = {}
    if artifacts is not None:
        root = artifacts.resolve(strict=True)
        if not root.is_dir():
            raise NotADirectoryError(root)
        inventory = {
            "artifact_root": str(root),
            "files": sorted(path.relative_to(root).as_posix() for path in root.rglob("*")
                            if path.is_file()),
        }
    serialized = json.dumps(draft, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    draft_path.parent.mkdir(parents=True, exist_ok=True)
    with draft_path.open("x", encoding="utf-8") as stream:
        stream.write(serialized)
    print(json.dumps({"draft": str(draft_path), **inventory}, ensure_ascii=False, indent=2))
    for note in notes:
        print(note, file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmds = parser.add_subparsers(dest="command", required=True)
    sub = cmds.add_parser("inspect")
    sub.add_argument("deck", type=Path, nargs="?")
    sub.add_argument("--out", type=Path)
    sub = cmds.add_parser("build", help="write a deck plus evidence; every fault is reported at once")
    sub.add_argument("plan", type=Path)
    sub.add_argument("output", type=Path)
    sub.add_argument("--starting-deck",type=Path)
    sub = cmds.add_parser("check-talk")
    sub.add_argument("plan",type=Path)
    sub = cmds.add_parser("render", help="export the deck to PDF and one PNG per page")
    sub.add_argument("deck", type=Path)
    sub.add_argument("out", type=Path)
    engines = sub.add_mutually_exclusive_group()
    engines.add_argument("--renderer", choices=["auto","libreoffice","powerpoint"], default="auto")
    engines.add_argument("--renderer-config", type=Path)
    sub.add_argument("--baseline-pdf", type=Path)
    sub.add_argument("--expect-font", action="append", default=[])
    sub = cmds.add_parser("check-content", help="report what each page actually shows")
    sub.add_argument("version", type=Path)
    sub = cmds.add_parser("scaffold-plan", help="write a fill-in plan skeleton from a case")
    sub.add_argument("case", type=Path)
    sub.add_argument("plan", type=Path)
    sub = cmds.add_parser("verify-claims", help="recompute numeric bindings and list numbers that need review")
    sub.add_argument("plan", type=Path)
    sub = cmds.add_parser("check-artifacts", help="check linked build and render records")
    sub.add_argument("version", type=Path)
    sub.add_argument("--preview", type=Path)
    sub = cmds.add_parser("scaffold-result", help="write a result draft and list existing artifacts")
    sub.add_argument("case", type=Path)
    sub.add_argument("draft", type=Path)
    sub.add_argument("--artifacts", type=Path)
    sub = cmds.add_parser("check-result")
    sub.add_argument("case",type=Path)
    sub.add_argument("result",type=Path)
    args = parser.parse_args()
    if args.command == "inspect":
        obj = inspect(args.deck)
        if args.out:
            write(args.out, obj)
        else:
            print(json.dumps(obj,ensure_ascii=False,indent=2))
    elif args.command == "build":
        report = build(args.plan, args.output, args.starting_deck)
        for item in report["errors"][:40]:
            print(json.dumps(item, ensure_ascii=False), file=sys.stderr)
        hidden = len(report["errors"]) - 40
        if hidden > 0:
            print(f"... {hidden} more errors; read {args.output / 'build_errors.json'}", file=sys.stderr)
        deck = args.output / "deck.pptx"
        print(deck if deck.is_file() else args.output / "build_errors.json")
        return 0 if report["status"] == "completed" else 2 if report["status"] in {"partial", "outline"} else 1
    elif args.command == "check-talk":
        summary, problems = audit(read(args.plan))
        for message in problems:
            print(message, file=sys.stderr)
        print(json.dumps({key: summary[key] for key in (
            "duration_seconds", "spoken_seconds", "qa_inside_seconds", "reserve_seconds",
            "remaining_seconds", "warnings",
        )}, ensure_ascii=False, indent=2))
        return 1 if problems else 2 if summary["warnings"] else 0
    elif args.command == "render":
        from render import render
        report = render(args.deck, args.out, args.renderer, args.renderer_config,
                        args.baseline_pdf, args.expect_font)
        print(json.dumps({key: report[key] for key in (
            "renderer", "rasterizer", "page_count", "issues") if key in report},
            ensure_ascii=False, indent=2))
        return 2 if report.get("issues") else 0
    elif args.command == "check-content":
        from pagecheck import check
        report = check(args.version)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if not report["page_count"] or report["summary"]["blank"]:
            return 1
        return 2 if report["problems"] else 0
    elif args.command == "scaffold-plan":
        plan, notes = scaffold(read(args.case), args.case)
        args.plan.parent.mkdir(parents=True, exist_ok=True)
        with args.plan.open("x", encoding="utf-8") as stream:
            json.dump(plan, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
        print(args.plan)
        for note in notes:
            print(note, file=sys.stderr)
    elif args.command == "verify-claims":
        plan = read(args.plan)
        checks = verify(plan, sources(plan, args.plan.resolve().parent, Report()))
        print(json.dumps([{"page": n, "checks": rows} for n, rows in enumerate(checks, 1)],
                         ensure_ascii=False, indent=2))
        if any(row["status"] in {"mismatch", "invalid_binding"} for rows in checks for row in rows):
            return 1
        return 2 if any(needs_review(row) for rows in checks for row in rows) else 0
    elif args.command == "check-artifacts":
        from check_artifacts import check
        report = check(args.version, args.preview or args.version / "preview")
        print(json.dumps(report, ensure_ascii=False, indent=2))
        statuses = {item["status"] for item in report["checks"]}
        return 1 if "fail" in statuses else 2 if statuses & {"review", "not_provided"} else 0
    elif args.command == "scaffold-result":
        scaffold_result(args.case, args.draft, args.artifacts)
    else:
        from result_contract import json_equal, validate
        case, result = read(args.case),read(args.result)
        if not isinstance(result, dict) or "case_id" not in case or "case_id" not in result or not json_equal(result["case_id"], case["case_id"]):
            raise ValueError("case_id mismatch")
        errors, gaps = validate(result,case.get("output_contract"))
        for msg in errors+gaps:
            print(msg,file=sys.stderr)
        return 1 if errors else (2 if gaps else 0)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        sys.exit(f"{type(exc).__name__}: {exc}")
