"""Export the final PPTX through an Office renderer, then inspect and rasterize its PDF."""
import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

from hashlib import sha256
import struct
from staging import staging_directory, publish

try:
    from pptx import Presentation
except ImportError:  # rendered previews need the same library that wrote the deck
    Presentation = None


def find(*names):
    for name in names:
        path = shutil.which(name)
        if path:
            return path
    return None


def sha(data):
    return sha256(data).hexdigest()


def load_fitz():
    """PyMuPDF when present; every other path in this module works without it."""
    try:
        import pymupdf
        return pymupdf
    except ImportError:
        return None


def configured_export(deck, folder, config_file):
    config_bytes = Path(config_file).read_bytes()
    config = json.loads(config_bytes.decode("utf-8-sig"))
    argv = config["argv"]
    if not isinstance(argv, list) or not argv or not all(isinstance(arg, str) and arg for arg in argv):
        raise ValueError("renderer config needs argv as a nonempty array of command arguments")
    fields = {field for arg in argv for field in re.findall(r"\{(input|output|outdir)\}", arg)}
    if "input" not in fields or not fields.intersection({"output", "outdir"}):
        raise ValueError("renderer argv needs {input} and either {output} or {outdir}")
    target = folder / (deck.stem + ".pdf")
    paths = {"{input}": str(deck), "{output}": str(target), "{outdir}": str(folder)}
    command = [re.sub(r"\{(?:input|output|outdir)\}", lambda m: paths[m[0]], arg) for arg in argv]
    result = subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=150)
    if result.returncode or not target.is_file():
        detail = (result.stderr or result.stdout).strip()
        raise RuntimeError(f"{command[0]} returned {result.returncode}, expected {target.name}. {detail}")
    renderer = {"renderer": config.get("name") or Path(command[0]).name,
                "renderer_executable": command[0], "renderer_config_sha256": sha(config_bytes)}
    return renderer, target


def export(deck, folder, renderer, config_file=None):
    if renderer == "auto":
        config_file = config_file or os.environ.get("PPT_RENDERER_CONFIG")
        if config_file:
            try:
                return configured_export(deck, folder, config_file)
            except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
                config = json.loads(Path(config_file).read_text(encoding="utf-8-sig"))
                if not config.get("try_local_on_failure"):
                    raise
                fallback = folder/"local-renderer"
                fallback.mkdir()
                engine = "libreoffice" if os.environ.get("SOFFICE") or find("soffice","libreoffice") else "powerpoint"
                try:
                    record, pdf = export(deck, fallback, engine)
                except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as retry:
                    raise RuntimeError(f"manifest renderer: {exc}; local renderer: {retry}") from retry
                record["previous_attempt"] = str(exc)
                return record,pdf
    binary = os.environ.get("SOFFICE") or shutil.which("soffice") or shutil.which("libreoffice")
    if renderer == "libreoffice" or (renderer == "auto" and binary):
        if not binary:
            raise RuntimeError("LibreOffice unavailable; set SOFFICE to its executable")
        profile = (folder/"lo-profile").as_uri()
        cmd = [binary,f"-env:UserInstallation={profile}","--headless","--convert-to","pdf:impress_pdf_Export",
               "--outdir",str(folder),str(deck)]
        result = subprocess.run(cmd,capture_output=True,text=True,errors="replace",timeout=150)
        if result.returncode or not (folder/(deck.stem+".pdf")).is_file():
            raise RuntimeError((result.stdout+" "+result.stderr).strip() or "no PDF from LibreOffice")
        return {"renderer": "LibreOffice"}, folder/(deck.stem+".pdf")
    if platform.system() != "Windows":
        raise RuntimeError("no Office renderer; set --renderer-config to the case converter's argv file or install LibreOffice Impress")
    # Run COM in a bounded worker. Close only the presentation opened by this worker.
    target = folder/(deck.stem+".pdf")
    proc = subprocess.run([sys.executable,"-B",__file__,"--powerpoint-worker",str(deck),str(target)],
                          capture_output=True,text=True,errors="replace",timeout=150)
    if proc.returncode or not target.is_file():
        raise RuntimeError(proc.stderr.strip() or "PowerPoint did not export a PDF")
    return {"renderer": "Microsoft PowerPoint "+proc.stdout.strip()},target


def ppt_worker(deck, target):
    try:
        import win32com.client
    except ImportError as exc:
        raise RuntimeError("PowerPoint COM requires pywin32; use the case converter or LibreOffice") from exc
    app = win32com.client.DispatchEx("PowerPoint.Application")
    presentation = app.Presentations.Open(str(deck),-1,0,0)
    try:
        presentation.SaveAs(str(target),32)
        print(app.Version)
    finally:
        presentation.Close()


def compact(text):
    return re.sub(r"\s+", "", text).casefold()


def hints(slide):
    for shape in slide.shapes:
        if shape.has_text_frame:
            yield from (p.text for p in shape.text_frame.paragraphs if p.text.strip())
        if shape.has_table:
            yield from (c.text for c in shape.table.iter_cells() if c.text.strip())


def font_name(name):
    # Some PDF writers put UTF-8 bytes in PDF names; the PDF reader exposes Latin-1.
    try:
        return name.encode("latin1").decode("utf-8")
    except UnicodeError:
        return name


def family_key(name):
    key = compact(name.split("+")[-1]).replace("-","")
    for native, english in (("微软雅黑","microsoftyahei"),("宋体","simsun"),("黑体","simhei")):
        key = key.replace(native,english)
    return key


def page_count(pdf, fitz):
    if fitz is not None:
        with fitz.open(pdf) as document:
            return len(document)
    tool = find("pdfinfo")
    if tool:
        result = subprocess.run([tool, str(pdf)], capture_output=True, text=True, errors="replace")
        match = re.search(r"^Pages:\s+(\d+)", result.stdout, flags=re.M)
        if match:
            return int(match.group(1))
    return None


def ruler(stage, pdf, fitz):
    """Write slide-NNN.png for every page; return the rasterizer name or None."""
    failures = []
    if fitz is not None:
        try:
            with fitz.open(pdf) as document:
                for number, page in enumerate(document, 1):
                    pix = page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5), colorspace=fitz.csRGB, alpha=False)
                    (stage / f"slide-{number:03d}.png").write_bytes(pix.tobytes("png"))
        except (RuntimeError, ValueError, OSError) as exc:
            failures.append(f"PyMuPDF: {exc}")
            for path in stage.glob("slide-*.png"):
                path.unlink()
        else:
            return "pymupdf"
    for tool, args in (("pdftoppm", ["-r", "110", "-png"]),
                       ("pdftocairo", ["-png", "-r", "110"])):
        binary = find(tool)
        if not binary:
            continue
        try:
            result = subprocess.run([binary, *args, str(pdf), str(stage / tool)],
                                    capture_output=True, text=True, errors="replace", timeout=150)
        except (OSError, subprocess.TimeoutExpired) as exc:
            failures.append(f"{tool}: {exc}")
        else:
            produced = list(stage.glob(f"{tool}-*.png"))
            if result.returncode == 0 and produced:
                for path in produced:
                    number = int(path.stem.rsplit("-", 1)[1])
                    path.rename(stage / f"slide-{number:03d}.png")
                return tool
            detail = (result.stderr or result.stdout).strip()[:300]
            failures.append(f"{tool}: {detail or 'no complete PNG output'}")
            for path in produced:
                path.unlink()
    if failures:
        raise RuntimeError("; ".join(failures))
    return None


def reader(pdf, fitz):
    """Return a callable page number -> PDF text, or None when nothing can read it."""
    if fitz is not None:
        document = fitz.open(pdf)
        return document, lambda number: document[number - 1].get_text()
    tool = find("pdftotext")
    if tool:
        def extract(number):
            result = subprocess.run([tool, "-f", str(number), "-l", str(number), "-layout", str(pdf), "-"],
                                    capture_output=True, text=True, errors="replace")
            return result.stdout
        return None, extract
    return None, None


def document_fonts(pdf, fitz):
    names = set()
    if fitz is not None:
        with fitz.open(pdf) as document:
            for page in document:
                names.update(font_name(entry[3]) for entry in page.get_fonts())
        return sorted(names)
    tool = find("pdffonts")
    if tool:
        result = subprocess.run([tool, str(pdf)], capture_output=True, text=True, errors="replace")
        for line in result.stdout.splitlines()[2:]:
            if line.strip():
                names.add(line.split()[0])
    return sorted(names)


def describe(stage):
    pages = []
    for path in sorted(stage.glob("slide-*.png"), key=lambda p: int(p.stem.split("-")[1])):
        number = int(path.stem.split("-")[1])
        raw = path.read_bytes()
        warnings = []
        if len(raw) < 4096:
            warnings.append(f"page image is only {len(raw)} bytes; the page may be empty")
        pages.append({"page": number, "png": path.name, "png_sha256": sha(raw),
                      "pixel_size": list(struct.unpack(">II",raw[16:24])), "warnings": warnings,
                      "text_to_review": [], "text_box_review": []})
    return pages


def compare(deck, pages, extract, fitz, document):
    """Flag slide text missing from the rendered PDF and text spilling out of its box."""
    prs = Presentation(deck)
    for number, slide in enumerate(prs.slides, 1):
        page = next((item for item in pages if item["page"] == number), None)
        if page is None:
            continue
        text = extract(number)
        flat = compact(text)
        chunks = list(hints(slide))
        page["text_to_review"] = [chunk for chunk in chunks if compact(chunk) not in flat]
        if "\ufffd" in text:
            page["warnings"].append("replacement character in PDF text")
        if not flat and chunks:
            page["warnings"].append("the PDF page carries no text although the slide does")
        if document is None or number > len(document):
            page["text_box_review"] = []
            continue
        pdf_page = document[number - 1]
        if abs(pdf_page.rect.width-prs.slide_width/12700)>1 or abs(pdf_page.rect.height-prs.slide_height/12700)>1:
            page["warnings"].append("PDF page size differs from the deck by more than 1 pt")
        page["pdf_fonts"] = sorted({font_name(entry[3]) for entry in pdf_page.get_fonts()})
        boxes = []
        for shape in slide.shapes:
            if not shape.has_text_frame or not shape.text.strip() or shape.rotation:
                continue
            x, y, w, h = [v/12700 for v in (shape.left, shape.top, shape.width, shape.height)]
            if compact(shape.text) not in compact(pdf_page.get_textbox(fitz.Rect(x-3, y-3, x+w+3, y+h+3))):
                boxes.append(shape.shape_id)
        page["text_box_review"] = boxes


def inspect_pdf(deck, pdf, stage, record, issues, fonts):
    """Rasterize and read one exported PDF, recording what could and could not be checked."""
    fitz = load_fitz()
    try:
        rasterizer = ruler(stage, pdf, fitz)
    except Exception as exc:
        rasterizer = None
        issues.append(f"{type(exc).__name__}: {exc}")
    if rasterizer is None:
        issues.append("no PDF rasterizer: install PyMuPDF (pip install pymupdf) or poppler-utils "
                      "(pdftoppm, pdftocairo) to get per-page PNG previews; slides.pdf is still usable")
    pages = describe(stage)
    count = page_count(pdf, fitz)
    slides = len(Presentation(deck).slides) if Presentation is not None else None
    record.update(page_count=len(pages) or count or 0, deck_page_count=slides,
                  rasterizer=rasterizer, pages=pages)
    if slides is not None and count is not None and count != slides:
        issues.append(f"the PDF has {count} pages but the deck has {slides}; check hidden slides "
                      f"and export settings")
    expected = slides if slides is not None else count
    if rasterizer and expected is not None and [page["page"] for page in pages] != list(range(1, expected + 1)):
        issues.append("the PNG page sequence does not match the deck")
    document, extract = reader(pdf, fitz)
    try:
        if extract is None:
            issues.append("no PDF text extractor: install PyMuPDF or poppler-utils to confirm that "
                          "slide text reached the PDF")
        elif Presentation is not None:
            compare(deck, pages, extract, fitz, document)
        record["pdf_fonts"] = document_fonts(pdf, fitz)
        used = [family_key(font) for font in record["pdf_fonts"]]
        record["requested_fonts_absent_from_pdf"] = [
            font for font in fonts if not any(family_key(font) in item for item in used)]
        if record["requested_fonts_absent_from_pdf"]:
            issues.append(f"requested fonts absent from the PDF: {record['requested_fonts_absent_from_pdf']}")
    finally:
        if document is not None:
            document.close()


def compare_baseline(pdf, baseline, pages):
    from PIL import Image, ImageChops

    fitz = load_fitz()
    if fitz is None:
        raise RuntimeError("baseline comparison requires PyMuPDF")
    with fitz.open(pdf) as current, fitz.open(baseline) as original:
        if len(current) != len(original):
            raise ValueError("baseline page count differs from the exported PDF")
        for entry in pages:
            index = entry["page"] - 1
            images = []
            for doc in (current, original):
                pix = doc[index].get_pixmap(matrix=fitz.Matrix(1.5, 1.5), colorspace=fitz.csRGB)
                images.append(Image.frombytes("RGB", (pix.width, pix.height), pix.samples))
            if images[0].size == images[1].size:
                entry["pixel_difference_bbox"] = ImageChops.difference(*images).getbbox()
            else:
                entry["warnings"].append("baseline page dimensions changed")


def render(deck, out, renderer="auto", config=None, baseline=None, fonts=()):
    """Export and inspect one deck. ``out`` always exists afterwards, issues included."""
    deck, out = Path(deck), Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    issues = []
    with staging_directory(out.parent) as folder:
        stage = folder / "ready"
        stage.mkdir()
        record = {"deck": str(deck), "pptx_sha256": None, "baseline_pdf_sha256": None,
                  "requested_fonts_absent_from_pdf": list(fonts)}
        pdf = None
        try:
            record["pptx_sha256"] = sha(deck.read_bytes())
            engine, pdf = export(deck.resolve(), folder, renderer, config)
            record.update(engine)
        except Exception as exc:
            issues.append(f"{type(exc).__name__}: {exc}")
        if pdf is not None and not pdf.read_bytes()[:1024].lstrip().startswith(b"%PDF-"):
            issues.append("converter returned a non-PDF file")
            pdf = None
        if pdf is not None:
            shutil.copyfile(pdf, stage / "slides.pdf")
            record["pdf_sha256"] = sha((stage / "slides.pdf").read_bytes())
            try:
                inspect_pdf(deck, pdf, stage, record, issues, fonts)
            except Exception as exc:
                issues.append(f"inspection failed: {type(exc).__name__}: {exc}")
            if baseline is not None:
                try:
                    record["baseline_pdf_sha256"] = sha(Path(baseline).read_bytes())
                    compare_baseline(pdf, baseline, record["pages"])
                except (ImportError, RuntimeError, ValueError, OSError) as exc:
                    issues.append(f"baseline comparison unavailable: {exc}")
        record.setdefault("pages", [])
        record.setdefault("page_count", len(record["pages"]))
        if load_fitz() is None and not find("pdftoppm","pdftocairo"):
            issues.append("PyMuPDF and Poppler rasterizers unavailable")
        record["issues"] = issues
        (stage / "render.json").write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
        archive, _ = publish(stage, out, "render")
        if archive:
            print(f"Archived: {archive}", file=sys.stderr)
    run_file = deck.parent/"run.json"
    if run_file.is_file():
        run = json.loads(run_file.read_text(encoding="utf-8"))
        if run.get("deck_sha256")==record["pptx_sha256"]:
            run.update(render="partial" if issues else "completed",
                       render_report=os.path.relpath(out/"render.json",deck.parent))
            run_file.write_text(json.dumps(run,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("deck",type=Path)
    parser.add_argument("out",type=Path)
    engines = parser.add_mutually_exclusive_group()
    engines.add_argument("--renderer",choices=["auto","libreoffice","powerpoint"],default="auto")
    engines.add_argument("--renderer-config",type=Path,help="JSON file describing the case-provided PPTX to PDF command")
    parser.add_argument("--baseline-pdf",type=Path)
    parser.add_argument("--expect-font",action="append",default=[])
    args = parser.parse_args()
    record = render(args.deck, args.out, args.renderer, args.renderer_config,
                    args.baseline_pdf, args.expect_font)
    print(args.out/"render.json")
    for issue in record["issues"]:
        print(issue, file=sys.stderr)
    return 2 if record["issues"] else 0


if __name__ == "__main__":
    try:
        if sys.argv[1:2] == ["--powerpoint-worker"]:
            ppt_worker(Path(sys.argv[2]), Path(sys.argv[3]))
        else:
            sys.exit(main())
    except Exception as exc:
        sys.exit(f"{type(exc).__name__}: {exc}")
