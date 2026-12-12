"""Check evidence, delivery and renders against the compiled deck."""
import json

from pptx import Presentation

from objects import sha
from verify_claims import needs_review


def check(folder, preview):
    checks = []

    def record(name, status, detail=None):
        checks.append({"check": name, "status": status, "detail": detail})

    def read(path):
        return json.loads(path.read_text(encoding="utf-8-sig"))

    deck = folder / "deck.pptx"
    digest = sha(deck.read_bytes())
    slides = Presentation(deck).slides
    pages = list(range(1, len(slides)+1))
    evidence = read(folder / "evidence.json")
    changes = read(folder / "changes.json")
    for name, report in (("evidence", evidence), ("changes", changes)):
        valid = report["deck_sha256"] == digest and [p["page"] for p in report["pages"]] == pages
        record(name, "pass" if valid else "fail")

    ref_keys = evidence["sources"].keys()
    unmapped = [page["page"] for page in evidence["pages"]
                if set(page["refs"]) - ref_keys
                or ((page["page_type"] == "content" or page["claim"]) and not page["refs"])]
    record("page_sources", "fail" if unmapped else "pass", unmapped)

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
        valid = talk["deck_sha256"] == digest and [p["page"] for p in talk["pages"]] == pages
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
        valid = (render["pptx_sha256"] == digest and pdf.is_file()
                 and render["pdf_sha256"] == sha(pdf.read_bytes())
                 and [p["page"] for p in render["pages"]] == pages)
        for page in render["pages"]:
            png = preview / f"slide-{page['page']:03d}.png"
            valid = (valid and png.is_file() and page["png"] == png.name
                     and sha(png.read_bytes()) == page["png_sha256"])
        record("render", "pass" if valid else "fail")
        review = [page["page"] for page in render["pages"]
                  if any(page[key] for key in ("warnings", "text_to_review", "text_box_review"))]
        fonts = render["requested_fonts_absent_from_pdf"]
        record("render_review", "review" if review or fonts else "pass",
               {"pages": review, "requested_fonts_absent_from_pdf": fonts})
    return {"deck_sha256": digest, "checks": checks}
