"""Evaluate six observable properties of the delivered presentation."""
import argparse
import json
from pathlib import Path

from deck import read, write
from verify import QUANTITY, FIGURE
from pptx import Presentation
from objects import shape_text, sha


def audit(folder):
    plan = read(folder/"plan.used.json")
    evidence = read(folder/"evidence.json")
    changes = read(folder/"changes.json") if (folder/"changes.json").is_file() else {}
    run = read(folder/"run.json")
    pages = evidence["pages"]
    elements = []

    def add(key, name, gaps, state="fail"):
        elements.append({"key":key,"name":name,"state":state if gaps else "pass","gaps":gaps})

    narrative,figures,speech = [],[],[]
    content = read(folder/"page_content.json") if (folder/"page_content.json").is_file() else {}
    structure = []
    prs = Presentation(folder/"presentation.pptx") if (folder/"presentation.pptx").is_file() else None
    for p in pages:
        loc = f"page {p['page']}"
        if p.get("skipped"):
            structure.append(f"{loc} skipped: {p['reason']}")
            narrative.append(f"{loc}: planned claim not delivered")
            speech.append(f"{loc}: no delivered notes")
            continue
        if not all(p.get(k) for k in ("role","claim","refs")) or set(p["refs"])-evidence["sources"].keys():
            narrative.append(f"{loc}: incomplete role, claim or sources")
        notes = p.get("notes","").split("\n\n[",1)[0].strip()
        if len(notes)<20:
            speech.append(f"{loc}: review short speaker notes ({len(notes)} characters)")
        slide = plan["slides"][p["page"]-1]
        if p["starting_page"]!=slide.get("existing"):
            structure.append(f"{loc}: starting page differs from plan")
        if slide.get("objects") and not p["bindings"]:
            figures.append(f"{loc}: objects have no evidence bindings")
        bindings = {b["object_id"]:b for b in p["bindings"] if b.get("refs")}
        if prs is None:
            structure.append(f"{loc}: deck missing")
            continue
        if not 1 <= p["deck_slide"] <= len(prs.slides):
            structure.append(f"{loc}: planned slide is absent")
            continue
        for shape in prs.slides[p["deck_slide"]-1].shapes:
            text = " ".join(shape_text(shape))
            needs_link = shape.has_chart or shape.has_table or FIGURE.search(text) or QUANTITY.search(text)
            if needs_link and shape.shape_id not in bindings:
                figures.append(f"{loc}: object {shape.shape_id} needs a specific source link")
    if prs is not None:
        actual_hash = sha((folder/"presentation.pptx").read_bytes())
        if run.get("deck_sha256")!=actual_hash or len(prs.slides)!=run["slide_count"]:
            structure.append("deck changed after build")
        verification = read(folder/"verify.json") if (folder/"verify.json").is_file() else {}
        if verification.get("deck_sha256")!=actual_hash:
            figures.append("numeric verification missing or stale")
        else:
            for item in verification["items"]:
                if item["state"]!="match":
                    figures.append(f"page {item['page']} {item['value']}: {item['state']} ({item['detail']})")
    expected = plan.get("slide_count",len(plan["slides"]))
    if run["slide_count"]!=expected:
        structure.append(f"delivered {run['slide_count']} of {expected} requested pages")
    structure += [f"page {i['page']}: {i['issue']}" for i in content.get("problems",[])]
    add("narrative","论文主线",narrative)
    add("structure","页结构",structure)
    add("figures","图表引用",figures)
    add("speech","讲解逻辑",speech,"gap")
    parts = changes.get("template_parts",[])
    if not changes.get("base_file"):
        add("template","模板约束",[] if not (plan.get("template") or plan.get("starting_deck")) else ["template missing"])
    else:
        add("template","模板约束",[f"{x['part']} changed" for x in parts if x["before"]!=x["after"]]
            or ([] if parts else ["no template parts recorded"]))
    report_path = folder/run.get("render_report","preview/render.json")
    if not report_path.is_file():
        add("export","导出渲染",["render report unavailable"],"gap")
    else:
        render = read(report_path)
        problems = list(render["issues"])
        if render.get("pptx_sha256")!=run["deck_sha256"] or render["page_count"]!=run["slide_count"]:
            problems.append("preview version or page count differs from the deck")
        if not (report_path.parent/"slides.pdf").is_file():
            problems.append("PDF unavailable")
        for page in render["pages"]:
            if not (report_path.parent/page["png"]).is_file() or any(page.get(k) for k in ("warnings","text_box_review","text_to_review")):
                problems.append(f"page {page['page']}: inspect PNG, text and layout")
        add("export","导出渲染",problems,"gap")
    result = {"elements":elements,"passed":sum(e["state"]=="pass" for e in elements),"total":6}
    write(folder/"audit.json",result)
    return result


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder",type=Path,required=True)
    result = audit(parser.parse_args().folder)
    print(json.dumps(result,ensure_ascii=False))
    raise SystemExit(0 if result["passed"]==6 else 2)
