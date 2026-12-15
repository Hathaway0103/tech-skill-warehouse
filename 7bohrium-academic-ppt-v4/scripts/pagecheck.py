"""Report what each page of a built deck actually shows to an audience."""
import json
from pathlib import Path

from pptx import Presentation

from objects import overflow, sha, shown_text, visual_count


def plan_pages(folder):
    """The evidence record for each page, so a cover is not blamed for having no notes."""
    evidence = folder / "evidence.json"
    if not evidence.is_file():
        return {}
    record = json.loads(evidence.read_text(encoding="utf-8-sig"))
    return {page.get("deck_slide", page["page"]): page for page in record.get("pages", [])}


def check(folder):
    """Measure every page: readable text, objects, text overflow and speaker notes.

    The evidence file describes the plan; this reads the deck that was saved, so a page
    whose text never reached the slide surfaces as a blank page instead of a pass.
    """
    folder = Path(folder)
    deck = folder / "presentation.pptx"
    if not deck.is_file():
        raise FileNotFoundError(f"{deck} is missing; run build before check-content")
    prs = Presentation(deck)
    planned = plan_pages(folder)
    pages, problems = [], []
    for deck_slide, slide in enumerate(prs.slides, 1):
        record = planned.get(deck_slide,{})
        number = record.get("page",deck_slide)
        text = shown_text(slide)
        visuals = visual_count(slide)
        spilled = [item for item in (overflow(shape) for shape in slide.shapes)
                   if item and item["ratio"] and item["ratio"] > 1.0]
        frame = slide.notes_slide.notes_text_frame if slide.has_notes_slide else None
        notes = frame.text if frame is not None else ""
        claim = record.get("claim")
        pages.append({"page":number, "deck_slide":deck_slide, "layout": slide.slide_layout.name,
                      "text_chars": len(text), "objects": len(slide.shapes),
                      "visuals": visuals, "notes_chars": len(notes.strip()),
                      "overflow": spilled})
        if record.get("skipped"):
            problems.append({"page":number,"issue":"planned content missing (placeholder)"})
        if not text and not visuals:
            problems.append({"page": number, "issue": "blank page: no text and no object"})
        elif not text:
            problems.append({"page": number, "issue": f"no readable text, only {visuals} object(s)"})
        elif not visuals and slide.shapes.title is not None and slide.shapes.title.text.strip()==text:
            problems.append({"page":number,"issue":"only the title contains visible content"})
        if spilled:
            problems.append({"page": number,
                             "issue": f"{len(spilled)} text frame(s) need more room than they have",
                             "overflow": spilled})
        if claim and not notes.strip():
            problems.append({"page": number, "issue": "no speaker notes for a page that makes a claim"})
    return {"deck": str(deck), "deck_sha256": sha(deck.read_bytes()),
            "page_count": len(pages), "pages": pages,
            "summary": {"blank": sum(1 for p in problems if p["issue"].startswith("blank")),
                        "textless": sum(1 for p in problems if p["issue"].startswith("no readable")),
                        "overflow": sum(1 for p in problems if p["issue"].endswith("than they have")),
                        "unnoted": sum(1 for p in problems if p["issue"].startswith("no speaker notes"))},
            "problems": problems}
