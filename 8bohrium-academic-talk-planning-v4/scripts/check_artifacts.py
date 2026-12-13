"""Check evidence, delivery and renders against the compiled deck."""
import json

from objects import sha
from pagecheck import check as check_content
from verify_claims import needs_review


def check(folder, preview):
    checks = []

    def record(name, status, detail=None):
        checks.append({"check": name, "status": status, "detail": detail})

    def read(path):
        return json.loads(path.read_text(encoding="utf-8-sig"))

    deck = folder / "deck.pptx"
    if not deck.is_file():
        errors = []
        notes = folder / "build_errors.json"
        if notes.is_file():
            errors = read(notes).get("errors", [])[:10]
        record("deck", "fail", {"missing": str(deck), "build_errors": errors})
        return {"deck_sha256": None, "checks": checks}

    digest = sha(deck.read_bytes())
    content = check_content(folder)
    pages = list(range(1, content["page_count"]+1))
    evidence = read(folder / "evidence.json")
    changes = read(folder / "changes.json")
    for name, report in (("evidence", evidence), ("changes", changes)):
        ids = [page["page"] for page in report["pages"]]
        order = [page.get("deck_slide", index + 1) for index, page in enumerate(report["pages"])]
        ordered = order == list(range(1, len(order)+1))
        skipped = report.get("skipped_pages", [])
        if report.get("deck_sha256") != digest or not ordered or len(ids) != len(pages):
            record(name, "fail", {"recorded_pages": ids, "deck_page_count": len(pages),
                                  "skipped_pages": skipped})
        elif skipped:
            record(name, "review", {"skipped_pages": skipped, "recorded_pages": ids})
        else:
            record(name, "pass")

    ref_keys = evidence["sources"].keys()
    unmapped = [page["page"] for page in evidence["pages"]
                if set(page["refs"]) - ref_keys
                or ((page["page_type"] == "content" or page["claim"]) and not page["refs"])]
    record("page_sources", "fail" if unmapped else "pass", unmapped)

    record("page_content", "fail" if content["summary"]["blank"] or not pages else
           "review" if content["problems"] else "pass", content["problems"])

    pending, conflicts = [], []
    for page in evidence["pages"]:
        for item in page["numeric_checks"]:
            if needs_review(item):
                entry = {"page": page["page"], **item}
                (pending if item["status"] == "review" else conflicts).append(entry)
    record("numeric_text", "fail" if conflicts else "review" if pending else "pass", conflicts + pending)

    talk_file = folder / "talk.json"
    if talk_file.is_file():
        talk = read(talk_file)
        valid = talk["deck_sha256"] == digest
        record("talk", "fail" if not valid else "review" if talk["warnings"] else "pass", talk["warnings"])
        by_page = {page["page"]: set(page["refs"]) for page in evidence["pages"]}
        unanswered = [q["question"] for q in talk["questions"]
                      if not q["pages"] or not set(q["refs"]).intersection(
                          ref for number in q["pages"] for ref in by_page.get(number, ())
                      )]
        record("qa_page_links", "review" if unanswered else "pass" if talk["questions"] else "not_provided",
               unanswered)
    else:
        record("talk", "not_provided")

    render_file = preview / "render.json"
    if not render_file.is_file():
        record("render", "not_provided")
    else:
        render = read(render_file)
        pdf = preview / "slides.pdf"
        issues = render.get("issues", [])
        if not pdf.is_file() or not render.get("pdf_sha256"):
            record("render", "fail", {"issues": issues})
        else:
            valid = (render.get("pptx_sha256") == digest
                     and render["pdf_sha256"] == sha(pdf.read_bytes()))
            preview_pages = render.get("pages", [])
            rendered = [page["page"] for page in preview_pages]
            for page in preview_pages:
                png = preview / f"slide-{page['page']:03d}.png"
                valid = (valid and page.get("png") == png.name and png.is_file()
                         and page.get("png_sha256") == sha(png.read_bytes()))
            record("render", "pass" if valid and rendered == pages else
                   "review" if valid and not rendered else "fail", {"rendered_pages": rendered})
            if not rendered:
                record("preview_png", "not_provided", issues)
                return {"deck_sha256": digest, "checks": checks}
        review = [page["page"] for page in render.get("pages", [])
                  if any(page.get(key) for key in ("warnings", "text_to_review", "text_box_review"))]
        fonts = render.get("requested_fonts_absent_from_pdf", [])
        record("render_review", "review" if review or fonts or issues else "pass",
               {"pages": review, "requested_fonts_absent_from_pdf": fonts, "issues": issues})
    return {"deck_sha256": digest, "checks": checks}
