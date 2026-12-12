"""Inspect PPTX inputs and compile a page mapping against the actual target template."""
import argparse
import json
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from zipfile import ZipFile

import pptx
from pptx import Presentation
from pptx.opc.constants import RELATIONSHIP_TYPE as RT

from objects import describe, insert, sha
from transfer import copy_shape


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def notes(slide):
    if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
        return slide.notes_slide.notes_text_frame.text
    return ""


def inspect(path):
    deck = Presentation(path)
    layouts = []
    for mi, master in enumerate(deck.slide_masters):
        for li, layout in enumerate(master.slide_layouts):
            layouts.append({"master": mi, "layout": li, "name": layout.name,
                            "slots": [describe(s) for s in layout.placeholders]})
    return {"sha256": sha(path.read_bytes()), "size_inches": [v/914400 for v in (deck.slide_width, deck.slide_height)],
            "layouts": layouts, "pages": [{"page": n, "layout": s.slide_layout.name, "notes": notes(s),
                                           "objects": [describe(o) for o in s.shapes]}
                                          for n, s in enumerate(deck.slides, 1)]}


def source_inventory(deck):
    if deck is None:
        return {}
    return {(i, s.shape_id): s for i, slide in enumerate(deck.slides, 1) for s in slide.shapes
            if not (s.is_placeholder and s.has_text_frame and not s.text.strip())}


def require_refs(refs, sources):
    if not isinstance(refs, list) or not refs or set(refs).difference(sources):
        raise ValueError(f"unresolved evidence references: {refs}")
    return refs


def binding(slide):
    layout = slide.slide_layout
    master = layout.slide_master
    theme = master.part.part_related_by(RT.THEME)
    return {"layout": str(layout.part.partname), "master": str(master.part.partname),
            "theme": str(theme.partname), "theme_sha256": sha(theme.blob)}


def add_page(deck, page, inventory, used, sources, base, number):
    mi, li = page.get("master", 0), page["layout"]
    if any(type(i) is not int or i < 0 for i in (mi, li)):
        raise ValueError("master and layout are zero-based integers")
    layout = deck.slide_masters[mi].slide_layouts[li]
    slide = deck.slides.add_slide(layout)
    size = deck.slide_width, deck.slide_height
    page_refs = list(require_refs(page["refs"], sources))
    for key in ("role", "claim", "notes"):
        if not page[key].strip():
            raise ValueError(f"empty {key}")
    if not page["objects"]:
        raise ValueError("empty page mapping")
    records, occupied = [], set()
    for item in page["objects"]:
        slot = item.get("slot")
        if "slot" in item:
            if slot in occupied:
                raise ValueError(f"duplicate slot {slot}")
            occupied.add(slot)
        elif not item.get("reason", "").strip():
            raise ValueError("explicit box needs a layout reason")
        refs = require_refs(item.get("refs", page["refs"]), sources)
        page_refs.extend(refs)
        origin = item.get("from")
        if origin is not None:
            origin = tuple(origin)
            if origin not in inventory:
                raise ValueError(f"unknown source page/object: {origin}")
            used.add(origin)
        if item["kind"] == "copy":
            if origin is None:
                raise ValueError("copy requires from [source_page, object_id]")
            rec = copy_shape(slide, item, inventory[origin], size)
        else:
            rec = insert(slide, item, base, size)
        records.append({**rec, "from": origin, "refs": refs, "slot": slot, "reason": item.get("reason")})
    refs = list(dict.fromkeys(page_refs))
    locators = [f"[{r}] {Path(sources[r]['file']).name} · {sources[r]['locator']}" for r in refs]
    frame = slide.notes_slide.notes_text_frame
    if frame is None:
        raise ValueError("no body placeholder on notes master")
    frame.text = page["notes"].strip() + "\n\n" + "\n".join(locators)
    return {"page": number, "role": page["role"], "claim": page["claim"], "refs": refs,
            "uncertainty": page.get("uncertainty", []), "notes": frame.text,
            "layout_name": layout.name, "inheritance": binding(slide), "objects": records}


def compile_plan(plan_path, out):
    if out.exists():
        raise FileExistsError(f"choose a new version directory: {out}")
    base = plan_path.resolve().parent
    plan = read(plan_path)
    template = (base / plan["template"]).resolve()
    source_path = (base / plan["starting_deck"]).resolve() if plan.get("starting_deck") else None
    source = Presentation(source_path) if source_path else None
    deck = Presentation(template)
    # Remove example pages while keeping the masters, layouts and theme in the target package.
    for sid in list(deck.slides._sldIdLst):
        deck.part.drop_rel(sid.rId)
        deck.slides._sldIdLst.remove(sid)
    sources = {}
    for key, ref in plan["sources"].items():
        path = (base / ref["file"]).resolve()
        digest = sha(path.read_bytes())
        if not ref["locator"].strip() or ref.get("sha256", digest) != digest:
            raise ValueError(f"check locator and source version for {key}")
        sources[key] = {**ref, "file": str(path), "sha256": digest}
    pages = plan["pages"]
    if not pages or len(pages) != plan.get("slide_count", len(pages)):
        raise ValueError("page count disagrees with plan")
    used, inventory, records = set(), source_inventory(source), []
    for n, page in enumerate(pages, 1):
        try:
            records.append(add_page(deck, page, inventory, used, sources, base, n))
        except Exception as exc:
            raise ValueError(f"page {n}: {exc}") from exc
    for drop in plan.get("omitted", []):
        key = tuple(drop["from"])
        if key not in inventory or key in used or not drop["reason"].strip():
            raise ValueError(f"invalid or conflicting omission: {drop}")
        used.add(key)
    if remaining := inventory.keys() - used:
        raise ValueError(f"unaccounted source page/object IDs: {sorted(remaining)}")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        stage = Path(tmp) / "version"
        stage.mkdir()
        file = stage / "deck.pptx"
        deck.save(file)
        reloaded = Presentation(file)
        if len(reloaded.slides) != len(records):
            raise ValueError("saved slide count mismatch")
        with ZipFile(template) as target, ZipFile(file) as actual:
            if bad := actual.testzip():
                raise ValueError(f"damaged part: {bad}")
            for slide, rec in zip(reloaded.slides, records):
                chain = binding(slide)
                if chain != rec["inheritance"] or notes(slide) != rec["notes"]:
                    raise ValueError(f"saved layout/notes mismatch on page {rec['page']}")
                rec["template_parts"] = {}
                for role in ("layout", "master", "theme"):
                    name = chain[role].lstrip("/")
                    rec["template_parts"][role] = {"input": sha(target.read(name)), "output": sha(actual.read(name))}
                by_id = {s.shape_id: s for s in slide.shapes}
                for obj in rec["objects"]:
                    s = by_id[obj["object_id"]]
                    if obj["slot"] is not None and (not s.is_placeholder or s.placeholder_format.idx != obj["slot"]):
                        raise ValueError(f"saved placeholder mismatch on page {rec['page']}")
                    obj["saved"] = describe(s)
        write(stage / "evidence.json", {"case_id": plan["case_id"], "sources": sources, "pages": records})
        write(stage / "changes.json", {"template": str(template), "template_sha256": sha(template.read_bytes()),
              "starting_deck": str(source_path) if source_path else None,
              "starting_deck_sha256": sha(source_path.read_bytes()) if source_path else None,
              "source_objects_accounted": len(used), "omitted": plan.get("omitted", []),
              "plan_path": str(plan_path.resolve()), "plan_sha256": sha(plan_path.read_bytes()),
              "deck_sha256": sha(file.read_bytes()), "python_pptx": pptx.__version__,
              "utc": datetime.now(timezone.utc).isoformat()})
        write(stage / "plan.json", plan)
        write(stage / "result.json", {"case_id": plan["case_id"], "status": "partial", "main_result": "deck.pptx",
              "evidence": "evidence.json", "changes": "changes.json",
              "uncertainty": ["Export, visual inspection and original case contract review pending."]})
        stage.rename(out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for cmd, left, right in [("inspect", "pptx", "json"), ("build", "plan", "out"),
                             ("check-result", "case", "result")]:
        p = commands.add_parser(cmd)
        p.add_argument(left, type=Path)
        p.add_argument(right, type=Path)
        if cmd == "check-result":
            p.add_argument("--contract", type=Path, help="JSON contract extracted from the actual case when stored separately or nested")
    args = parser.parse_args()
    if args.command == "inspect":
        write(args.json, inspect(args.pptx))
    elif args.command == "build":
        compile_plan(args.plan, args.out)
    else:
        from result_contract import json_equal, validate
        case, result = read(args.case), read(args.result)
        if not json_equal(case["case_id"], result["case_id"]):
            raise ValueError("case_id mismatch")
        contract = read(args.contract) if args.contract else case.get("output_contract")
        errors, gaps = validate(result, contract)
        if contract is None and not args.contract:
            gaps.append("Read task.md and case.json for the original contract location; pass its JSON via --contract.")
        for item in errors + gaps:
            print(item, file=sys.stderr)
        return 1 if errors else (2 if gaps else 0)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        sys.exit(f"{type(exc).__name__}: {exc}")
