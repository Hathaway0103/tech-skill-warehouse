"""Extract PDF page previews, text spans, and table candidates with source coordinates."""

import csv

from artifacts import pymupdf_module, render_preview
from sources import sha256


def prepare_pdf(source, directory, pages, dpi, report_writer):
    module = pymupdf_module()
    if module is None:
        raise ValueError("PDF preparation requires PyMuPDF")
    if not 36 <= dpi <= 600:
        raise ValueError("prep DPI must be between 36 and 600")
    evidence = {"source": str(source.resolve()), "sha256": sha256(source), "pages": []}
    notes = []
    with module.open(source) as document:
        if not document.is_pdf:
            raise ValueError("prep expects a PDF original")
        requested = list(dict.fromkeys(pages or range(1, min(len(document), 5) + 1)))
        if not requested or any(page < 1 or page > len(document) for page in requested):
            raise ValueError(f"page selection must be within 1–{len(document)}")
        evidence["document_pages"] = len(document)
        if len(requested) < len(document):
            notes.append(f"Prepared {len(requested)} of {len(document)} pages; use --page for the needed pages")
        for number in requested:
            page = document[number-1]
            preview = directory / f"page-{number}.png"
            render_preview(page, preview, dpi, False)
            runs, candidates = [], []
            for block in page.get_text("dict", flags=module.TEXTFLAGS_DICT & ~module.TEXT_PRESERVE_IMAGES)["blocks"]:
                for line in block.get("lines", []):
                    for span in line.get("spans", []):
                        record = {key: span[key] for key in ("text", "bbox", "font", "size")}
                        runs.append(record)
                        x0, y0, x1, y1 = record["bbox"]
                        if y0 > page.rect.height * .8 or x1 < page.rect.width * .2:
                            candidates.append({"text": record["text"], "bbox": record["bbox"],
                                               "candidate": "label near bottom" if y0 > page.rect.height * .8
                                               else "label near left"})
            if not runs:
                notes.append(f"Page {number} has no extractable text; inspect preview or use OCR")
            tables = []
            try:
                for table_id, table in enumerate(page.find_tables().tables, 1):
                    name = f"page-{number}-table-{table_id}.csv"
                    rows = table.extract()
                    location = f"{source.name} page {number} table {table_id}"
                    with (directory / name).open("w", encoding="utf-8", newline="") as stream:
                        writer = csv.writer(stream)
                        writer.writerow([*(f"column_{i+1}" for i in range(table.col_count)), "original_locator"])
                        for row_id, row in enumerate(rows, 1):
                            bbox = table.rows[row_id-1].bbox
                            writer.writerow([*row, f"{location} row {row_id} bbox {bbox}"])
                    tables.append({"path": name, "bbox": table.bbox, "rows": len(rows),
                                   "review": "Confirm rows, headers, units and values against the PDF"})
            except (ValueError, RuntimeError) as exc:
                notes.append(f"Page {number} table detection failed: {exc}")
            evidence["pages"].append({"number": number, "preview": preview.name, "size_pt": list(page.rect)[2:],
                                      "text_runs": runs, "label_candidates": candidates,
                                      "table_candidates": tables})
            report_writer(directory / "prep.json", evidence)
    return {"status": "partial" if notes else "completed", "warnings": notes, "exports": {},
            "source": evidence["source"], "source_sha256": evidence["sha256"], "evidence": "prep.json"}
