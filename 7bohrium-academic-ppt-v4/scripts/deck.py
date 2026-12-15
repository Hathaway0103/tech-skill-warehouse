"""Inspect a layout or starting deck, compile an evidence plan, or check a case result."""
import argparse
import json
import sys
import io
import re
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

from staging import staging_directory, publish


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False)+"\n", encoding="utf-8")


def snapshot(slide):
    from objects import describe
    notes = slide.notes_slide.notes_text_frame if slide.has_notes_slide else None
    return {"layout": slide.slide_layout.name, "objects": [describe(s) for s in slide.shapes],
            "notes": notes.text if notes is not None else ""}


def inspect(deck):
    from pptx import Presentation
    from objects import describe
    prs = Presentation(example_template(read(deck)) if deck and deck.suffix.lower()==".json" else deck)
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


def placeholder_slide(prs, page, note):
    """Keep the requested page count: a page that failed to build still occupies its slot."""
    try:
        from pptx.util import Inches, Pt
        layouts = prs.slide_masters[0].slide_layouts
        slide = prs.slides.add_slide(layouts[0])
        w, h = (v/914400 for v in (prs.slide_width, prs.slide_height))
        box = slide.shapes.add_textbox(Inches(w*.08), Inches(h*.30), Inches(w*.84), Inches(h*.30))
        frame = box.text_frame
        frame.word_wrap = True
        title = (page.get("claim") or page.get("role") or "this page") if isinstance(page, dict) else "this page"
        frame.text = f"UNFINISHED: {title}"
        for paragraph in frame.paragraphs:
            for run in paragraph.runs:
                run.font.size = Pt(24)
                run.font.bold = True
        note_frame = slide.notes_slide.notes_text_frame
        if note_frame is not None:
            note_frame.text = f"计划页未生成，页序保留。原因：{note}"
        return slide
    except Exception:
        return None


def sources(plan, base, report):
    from objects import sha
    result = {}
    for key, spec in plan["sources"].items():
        try:
            path = (base / spec["file"]).resolve()
            digest = sha(path.read_bytes())
            if "sha256" in spec and spec["sha256"] != digest:
                raise ValueError(f"source version mismatch: {key}")
            if not spec["locator"].strip():
                raise ValueError(f"source needs a page, section, figure or row range: {key}")
            result[key] = {**spec, "file": str(path), "sha256": digest}
        except (KeyError, TypeError, ValueError, OSError) as exc:
            report["errors"].append({"where":f"sources.{key}", "message":str(exc)})
    return result


def select_refs(obj, known, fallback=None):
    refs = obj.get("refs", fallback)
    if not isinstance(refs, list) or not refs or set(refs)-known.keys():
        raise ValueError(f"missing or unresolved source references: {refs}")
    return refs


def index(value, length, label):
    if type(value) is not int or not 0 <= value < length:
        raise ValueError(f"{label} index out of range: {value}")
    return value


def stable_zip(data, embedded=False, original=None):
    """Normalize new workbooks and ZIP member timestamps; retain existing embedded resources."""
    dest = io.BytesIO()
    with ZipFile(io.BytesIO(data)) as src, ZipFile(dest, "w") as out:
        for name in sorted(src.namelist()):
            body = src.read(name)
            if name.startswith("ppt/embeddings/") and name.endswith(".xlsx"):
                if original is None or name not in original.namelist() or original.read(name) != body:
                    body = stable_zip(body, embedded=True)
            if embedded and name == "docProps/core.xml":
                body = re.sub(rb"(<dcterms:(created|modified)[^>]*>)[^<]*(</dcterms:\2>)",
                              rb"\g<1>1980-01-01T00:00:00Z\3",body)
            out.writestr(ZipInfo(name,(1980,1,1,0,0,0)), body, compress_type=ZIP_DEFLATED)
    return dest.getvalue()


def example_template(spec):
    """Build the text-only demonstration fixture in memory. Real .pptx files go directly to Office."""
    from pptx import Presentation
    from pptx.util import Inches
    from pptx.enum.shapes import MSO_SHAPE
    if spec.get("format") != "ppt7-demo-v1":
        raise ValueError("use an actual .pptx template or the supplied demonstration specification")
    prs = Presentation()
    prs.slide_width, prs.slide_height = spec["size_emu"]
    slot = prs.slide_layouts[5].placeholders[0]
    top, height = slot.top, slot.height
    slot.left = Inches(0.7)
    slot.top, slot.height = top, height
    slot.width = prs.slide_width - Inches(1.4)
    for title in spec["sample_titles"]:
        slide = prs.slides.add_slide(prs.slide_layouts[5])
        slide.shapes.title.text = title
        slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(.75), Inches(1.45), Inches(11.75), Inches(.06))
        slide.shapes.add_textbox(Inches(.75), Inches(6.8), Inches(6), Inches(.4)).text = spec["footer"]
    stream = io.BytesIO()
    prs.save(stream)
    stream.seek(0)
    return stream


def process(plan, base, stage, report):
    import pptx
    from pptx import Presentation
    from objects import insert, revise, sha, shown_text, overflow, visual_count

    if "template" in plan and "starting_deck" in plan:
        raise ValueError("build from the master template OR edit the starting deck; see template transfer guidance")
    path = plan.get("starting_deck") or plan.get("template")
    path = (base / path).resolve() if path else None
    source_hash = sha(path.read_bytes()) if path else None
    if "base_sha256" in plan and source_hash != plan["base_sha256"]:
        raise ValueError("starting deck/template hash mismatch")
    refs = sources(plan, base, report)
    source = path
    if path and "template" in plan and path.suffix.lower()==".json":
        source = example_template(read(path))
    prs = Presentation(source)
    originals = list(prs.slides)
    before = [snapshot(s) for s in originals] if "starting_deck" in plan else []
    pages = plan["slides"]
    if not pages:
        raise ValueError("empty slide plan")
    if len(pages) != plan.get("slide_count",len(pages)):
        report["errors"].append({"where":"slide_count","message":"planned pages differ from requested count"})
    size = (prs.slide_width, prs.slide_height)
    existing = [p["existing"] for p in pages if isinstance(p,dict) and "existing" in p]
    if "starting_deck" in plan:
        drop = plan.get("drop", [])
        selected = existing + drop
        if any(type(i) is not int for i in selected) or sorted(selected) != list(range(1,len(originals)+1)):
            raise ValueError("list each starting page exactly once as existing or drop")
    elif existing:
        raise ValueError("existing slide requires starting_deck")
    page_records, changes, final_slides = [], [], []
    for n, page in enumerate(pages, 1):
        where = "page"
        if not isinstance(page, dict):
            report["errors"].append({"page":n,"where":where,"message":"expected a page object"})
            placeholder = placeholder_slide(prs,page,"invalid page object")
            if placeholder is None:
                page_records.append({"page":n,"deck_slide":None,"skipped":True,"reason":"invalid page object"})
            else:
                final_slides.append(placeholder)
                page_records.append({"page":n,"deck_slide":len(final_slides),"skipped":True,
                                     "placeholder":True,"reason":"invalid page object"})
            continue
        try:
            where = "refs"
            page_refs = select_refs(page, refs)
            for field in ("role","claim"):
                where = field
                if not page.get(field, "").strip():
                    raise ValueError(f"missing {field}")
            orig = page.get("existing")
            old = {}
            if orig is not None:
                slide = originals[orig-1]
                old = before[orig-1]
            else:
                where = "layout"
                mi = index(page.get("master",0), len(prs.slide_masters), "master")
                layouts = prs.slide_masters[mi].slide_layouts
                slide = prs.slides.add_slide(layouts[index(page["layout"],len(layouts),"layout")])
                if page.get("edits"):
                    raise ValueError("edits require an existing page")
            bindings = []
            def bind(item, rec):
                rec["refs"] = select_refs(item, refs, page_refs)
                if "cell_refs" in item:
                    rec["cell_refs"] = item["cell_refs"]
                bindings.append(rec)
            occupied = set()
            for k, link in enumerate(page.get("links",[])):
                where = f"links[{k}]"
                shape = next((s for s in slide.shapes if s.shape_id == link["id"]),None)
                if shape is None:
                    raise ValueError(f"source link targets missing object {link['id']}")
                rec = {"object_id":shape.shape_id,"name":shape.name,"kind":"retained","detail":link.get("detail","")}
                if "csv" in link:
                    from objects import chart_data
                    if not shape.has_chart:
                        raise ValueError("a retained chart binding requires a chart")
                    _, data = chart_data(base, link)
                    rec.update(data)
                bind(link, rec)
            for k, item in enumerate(page.get("edits",[])):
                where = f"edits[{k}]"
                rec = revise(slide, item, base, size)
                bind(item, rec)
            for k, item in enumerate(page.get("objects",[])):
                where = f"objects[{k}]"
                if "slot" in item:
                    if item["slot"] in occupied:
                        raise ValueError(f"duplicate slot {item['slot']}")
                    occupied.add(item["slot"])
                rec = insert(slide, item, base, size)
                bind(item, rec)
            page_refs = list(dict.fromkeys([*page_refs,*(key for b in bindings for key in b["refs"])]))
            where = "notes"
            if "notes" in page:
                note_text = page["notes"]
                if not isinstance(note_text,str):
                    raise ValueError(f"speaker notes must be a string, got {type(note_text).__name__}")
                if not note_text.strip():
                    raise ValueError("empty speaker notes")
                locations = [f"[{key}] {Path(refs[key]['file']).name} · {refs[key]['locator']}" for key in page_refs]
                frame = slide.notes_slide.notes_text_frame
                if frame is None:
                    raise ValueError("notes master has no BODY placeholder")
                frame.text = note_text.rstrip()+"\n\n"+"\n".join(locations)
            elif not old.get("notes"):
                raise ValueError("provide speaker notes for this slide")
            where = "content"
            if not shown_text(slide) and not visual_count(slide):
                from pptx.enum.shapes import PP_PLACEHOLDER
                body = next((s for s in slide.placeholders if s.has_text_frame and
                             s.placeholder_format.type in (PP_PLACEHOLDER.BODY, PP_PLACEHOLDER.OBJECT)), None)
                w,h = (v/914400 for v in size)
                position = {"slot":body.placeholder_format.idx} if body is not None else {"box":[w*.08,h*.28,w*.84,h*.38]}
                binding = insert(slide, {"kind":"text","text":page["claim"],**position},base,size)
                bindings.append({**binding,"refs":page_refs})
                report["warnings"].append({"page":n,"where":"claim","message":"Placed claim in empty slide body"})
            for binding in bindings:
                for message in binding.get("warnings",[]):
                    report["warnings"].append({"page":n,"where":f"object {binding['object_id']}","message":message})
            for shape in slide.shapes:
                measure = overflow(shape)
                if measure and measure["ratio"] > 1:
                    report["warnings"].append({"page":n,"where":f"object {shape.shape_id}",
                        "message":f"estimated text needs {measure['needed_inches']}in in a {measure['box_inches']}in box"})
            fresh = snapshot(slide)
            page_records.append({"page": n, "deck_slide":len(final_slides)+1, "starting_page": orig, "role": page["role"], "claim": page["claim"],
                                 "layout": fresh["layout"], "refs": page_refs, "bindings": bindings,
                                 "notes": fresh["notes"], "uncertainty": page.get("uncertainty",[])})
            changes.append({"page":n,"starting_page":orig, "reason":page.get("reason",page["role"]),
                            **diff(old,fresh)})
            final_slides.append(slide)
        except (ValueError, KeyError, IndexError, AttributeError, TypeError, OSError, ImportError, RuntimeError, re.error) as exc:
            message = f"{type(exc).__name__}: {exc}"
            report["errors"].append({"page":n, "where":where,"message":message})
            placeholder = placeholder_slide(prs,page,message)
            meta = {"page":n,"skipped":True,"starting_page":page.get("existing"),"reason":message,
                    "role":page.get("role") if isinstance(page,dict) else None,
                    "refs":page.get("refs",[]) if isinstance(page,dict) else [],
                    "claim":page.get("claim") if isinstance(page,dict) else None}
            if placeholder is None:
                page_records.append({**meta,"deck_slide":None})
            else:
                final_slides.append(placeholder)
                page_records.append({**meta,"deck_slide":len(final_slides),"placeholder":True})
    for record in page_records:
        planned = plan["slides"][record["page"]-1]
        if isinstance(planned, dict) and "planned_seconds" in planned:
            record["planned_seconds"] = planned["planned_seconds"]
    report["skipped"] = [p["page"] for p in page_records if p.get("skipped")]
    report["placeholders"] = [p["page"] for p in page_records if p.get("placeholder")]
    report["pages"] = len(final_slides)
    report["status"] = "partial" if report["errors"] else "completed"
    write(stage/"evidence.json", {"case_id":plan.get("case_id"), "audience":plan.get("audience"),
          "duration_minutes":plan.get("duration_minutes"), "sources":refs,"pages":page_records})
    if not final_slides:
        raise ValueError("no deliverable slides; see per-page diagnostics")
    ids = prs.slides._sldIdLst
    by_id = {x.id:x for x in ids}
    keep = [by_id[s.slide_id] for s in final_slides]
    for elem in list(ids):
        if elem not in keep:
            prs.part.drop_rel(elem.rId)
        ids.remove(elem)
    for elem in keep:
        ids.append(elem)
    for record in page_records:
        if record.get("skipped"):
            continue
        original = final_slides[record["deck_slide"]-1]
        page = pages[record["page"]-1]
        if "existing" in page and not any(page.get(k) for k in ("edits","objects","notes")):
            if snapshot(original) != before[page["existing"]-1]:
                raise ValueError("an untargeted page changed; inspect shared chart or other reused parts")
    pptfile = stage / "presentation.pptx"
    prs.save(pptfile)
    if path:
        with ZipFile(source) as original:
            normalized = stable_zip(pptfile.read_bytes(), original=original)
    else:
        normalized = stable_zip(pptfile.read_bytes())
    pptfile.write_bytes(normalized)
    with ZipFile(pptfile) as z:
        if z.testzip():
            raise ValueError("invalid output PPTX")
    reopened = Presentation(pptfile)
    if len(reopened.slides) != len(final_slides):
        raise ValueError("saved page order/count mismatch")
    for slide, expected in zip(reopened.slides, final_slides):
        if snapshot(slide) != snapshot(expected):
            raise ValueError("slide content changed on save/reopen")
    digest = sha(pptfile.read_bytes())
    template_parts = []
    if path:
        with ZipFile(source) as old_zip, ZipFile(pptfile) as new_zip:
            for part in sorted(old_zip.namelist()):
                if part.startswith(("ppt/slideMasters/","ppt/slideLayouts/","ppt/theme/")):
                    old_hash = sha(old_zip.read(part))
                    new_hash = sha(new_zip.read(part)) if part in new_zip.namelist() else None
                    template_parts.append({"part":part,"before":old_hash,"after":new_hash})
    write(stage/"changes.json", {"base_file":str(path) if path else None, "base_sha256":source_hash,
          "deck_sha256":digest, "dropped_starting_pages":plan.get("drop",[]),"skipped_pages":report["skipped"],
          "placeholder_pages":report.get("placeholders",[]),
          "template_parts":template_parts,"pages":changes})
    write(stage/"run.json", {"deck_file":"presentation.pptx","case_id":plan.get("case_id"),"build":report["status"],"render":"pending",
          "python_pptx":pptx.__version__,
          "slide_count":len(final_slides),"placeholders":report.get("placeholders",[]),
          "size_inches":[v/914400 for v in size],"deck_sha256":digest})


def build(plan_path, output, starting_deck=None):
    output.parent.mkdir(parents=True,exist_ok=True)
    from hashlib import sha256
    report = {"status":"failed","errors":[],"warnings":[],"pages":0,"skipped":[],"placeholders":[]}
    with staging_directory(output.parent) as stage:
        try:
            plan = read(plan_path)
            if starting_deck is not None:
                plan["starting_deck"] = str(starting_deck.resolve())
            def resolve_files(obj):
                if isinstance(obj, list):
                    for item in obj:
                        resolve_files(item)
                elif isinstance(obj, dict):
                    for key, value in obj.items():
                        if key in {"starting_deck","template","file","csv"} and isinstance(value,str):
                            obj[key] = str((plan_path.resolve().parent/value).resolve())
                        else:
                            resolve_files(value)
            resolve_files(plan)
            write(stage/"plan.used.json",plan)
            process(plan,plan_path.resolve().parent,stage,report)
            run = read(stage/"run.json")
            write(stage/"run.json", {**run,"plan":str(plan_path.resolve()),"plan_sha256":sha256(plan_path.read_bytes()).hexdigest()})
        except Exception as exc:
            report.update(status="failed",pages=0)
            (stage/"presentation.pptx").unlink(missing_ok=True)
            report["errors"].append({"where":"build","message":f"{type(exc).__name__}: {exc}"})
            write(stage/"run.json",{"deck_file":"presentation.pptx","build":"failed","render":"skipped","slide_count":0})
        write(stage/"build_errors.json",report)
        archive, diagnostic = publish(stage, output, "build", failed=report["status"]=="failed")
        if diagnostic:
            print(f"Prior build retained. Diagnostics: {diagnostic}", file=sys.stderr)
        elif archive:
            print(f"Archived: {archive}", file=sys.stderr)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmds = parser.add_subparsers(dest="command", required=True)
    sub = cmds.add_parser("inspect")
    sub.add_argument("deck", type=Path, nargs="?")
    sub.add_argument("--out", type=Path)
    sub = cmds.add_parser("build")
    sub.add_argument("plan", type=Path)
    sub.add_argument("output", type=Path)
    sub.add_argument("--starting-deck",type=Path)
    sub = cmds.add_parser("check-content")
    sub.add_argument("folder",type=Path)
    sub = cmds.add_parser("pack")
    from pack import arguments as pack_arguments
    pack_arguments(sub)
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
        record = build(args.plan,args.output,args.starting_deck)
        summary = {k:record.get(k) for k in ("status","pages","skipped","placeholders")}
        summary.update(deck=str(args.output/"presentation.pptx") if record["pages"] and (args.output/"presentation.pptx").is_file() else None,
                       errors=len(record["errors"]),warnings=len(record["warnings"]))
        print(json.dumps(summary,ensure_ascii=False))
        for err in record["errors"][:40]:
            print(json.dumps(err,ensure_ascii=False), file=sys.stderr)
        return {"completed":0,"partial":2,"failed":1}[record["status"]]
    elif args.command == "check-content":
        from pagecheck import check
        content = check(args.folder)
        write(args.folder/"page_content.json", content)
        print(json.dumps(content["summary"]))
        return 2 if content["problems"] else 0
    elif args.command == "pack":
        from pack import pack
        return pack(args.case,args.folder,args.out)
    else:
        from result_contract import json_equal, validate
        from pack import delivery_errors
        case, result = read(args.case),read(args.result)
        if not isinstance(result, dict) or "case_id" not in case or "case_id" not in result or not json_equal(result["case_id"], case["case_id"]):
            raise ValueError("case_id mismatch")
        errors, gaps = validate(result,case.get("output_contract"))
        errors.extend(delivery_errors(result, args.result.parent))
        for msg in errors+gaps:
            print(msg,file=sys.stderr)
        return 1 if errors else (2 if gaps else 0)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        sys.exit(f"{type(exc).__name__}: {exc}")
