"""Inspect exports and make scoped, auditable edits to supplied SVG source."""

import base64
import hashlib
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from xml.etree import ElementTree

from sources import sha256


SVG = "http://www.w3.org/2000/svg"
TEXT_TAGS = {f"{{{SVG}}}{tag}" for tag in ("text", "tspan")}
PAINT_PROPERTIES = {"fill", "fill-opacity", "stroke", "stroke-width", "stroke-opacity",
                    "stroke-dasharray", "opacity", "font-family", "font-size",
                    "font-weight", "font-style"}


def parse_svg(path):
    from lxml import etree

    parser = etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True)
    tree = etree.parse(str(path), parser)
    if tree.getroot().tag != f"{{{SVG}}}svg":
        raise ValueError(f"{path}: expected a namespaced SVG document")
    if tree.docinfo.internalDTD is not None:
        # Matplotlib emits the standard SVG PUBLIC declaration without any entities.
        if tree.docinfo.internalDTD.entities() or tree.docinfo.system_url != "http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd":
            raise ValueError("SVG contains an unsupported DTD")
    return tree


def svg_objects(tree):
    objects = {}
    for element in tree.getroot().iter():
        if element.get("id"):
            if element.get("id") in objects:
                raise ValueError(f"duplicate SVG id {element.get('id')!r}")
            objects[element.get("id")] = element
    return objects


def inspect_svg(path):
    tree = read_svg(path)
    root = tree.getroot()
    objects = svg_objects(tree)
    fonts = set()
    for element in root.iter():
        if element.tag not in TEXT_TAGS:
            continue
        style = element.get("style", "")
        names = re.findall(r"(?:^|;)\s*font-family\s*:\s*([^;]+)", style)
        shorthand = re.findall(r"(?:^|;)\s*font\s*:[^;]*?\d+(?:\.\d+)?(?:px|pt)\s+([^;]+)", style)
        for declaration in [element.get("font-family", ""), *names, *shorthand]:
            fonts.update(part.strip().strip("'\"") for part in declaration.split(",") if part.strip())
    return {"width": root.get("width"), "height": root.get("height"),
            "viewBox": root.get("viewBox"), "id_count": len(objects),
            "text_objects": len(root.findall(f".//{{{SVG}}}text")),
            "declared_fonts": sorted(fonts),
            "embedded_rasters": len(root.findall(f".//{{{SVG}}}image"))}


def read_svg(path):
    data = path.read_bytes()
    if re.search(br"<!ENTITY\b", data, re.I):
        raise ValueError("SVG contains an entity declaration")
    tree = ElementTree.ElementTree(ElementTree.fromstring(data))
    if tree.getroot().tag != f"{{{SVG}}}svg":
        raise ValueError(f"{path}: expected a namespaced SVG")
    return tree


def edit_svg(input_file, edits, output_file):
    from lxml import etree

    tree = parse_svg(input_file)
    safe_render_inputs(tree)
    if any(edit["field"] == "text" for edit in edits) and not tree.getroot().findall(f".//{{{SVG}}}text"):
        raise ValueError("SVG has no editable text objects; labels may be outlines. Rebuild from source data.")
    objects = svg_objects(tree)
    undo, receipts = [], []
    before = etree.tostring(tree, method="c14n", with_comments=True)
    seen = set()
    for op in edits:
        key, field = op["id"], op["field"]
        child = tuple(op.get("child", []))
        location = (key, child, field)
        if location in seen:
            raise ValueError(f"repeated edit of {key}.{field} at {child}")
        seen.add(location)
        elem = objects[key] if key else tree.getroot()
        for ordinal in child:
            if type(ordinal) is not int or ordinal < 0:
                raise ValueError(f"{key}: child indices must be nonnegative integers")
            elem = [node for node in elem if isinstance(node.tag, str)][ordinal]
        new = op["value"]
        if not isinstance(new, str) or not op.get("reason"):
            raise ValueError(f"{key}.{field} requires a string value and reason")
        if field == "text":
            if elem.tag not in TEXT_TAGS or len(elem):
                raise ValueError(f"{key}: target a leaf SVG text or tspan ID")
            if not op.get("source"):
                raise ValueError(f"{key}: a text revision requires source evidence")
            old = elem.text
            elem.text = new
            undo.append((elem, field, old))
        elif field in PAINT_PROPERTIES:
            if any(c in new for c in (";", "{", "}", "!", "\\", "<", ">")) or re.search(r"url\s*\(", new, re.I):
                raise ValueError(f"{key}.{field}: expected a simple SVG presentation value")
            # Write an inline property so generated figures with inline paint can be edited.
            old = elem.get("style")
            if old and ("url(" in old.lower() or "\\" in old):
                raise ValueError(f"{key}: inline style has complex CSS; use the original editor")
            declarations = [clause for clause in (old or "").split(";") if clause.strip()]
            declarations = [clause for clause in declarations
                            if clause.split(":", 1)[0].strip().lower() != field]
            visible_before = [clause.split(":", 1)[-1].strip() for clause in (old or "").split(";")
                              if clause.split(":", 1)[0].strip().lower() == field]
            elem.set("style", ";".join([*declarations, f"{field}:{new}"]))
            undo.append((elem, "style", old))
            old = visible_before[-1] if visible_before else elem.get(field)
        else:
            raise ValueError(f"{key}.{field}: edit a paint property or leaf text")
        receipts.append({"id": key, "child": child, "field": field, "before": old, "after": new,
                         "reason": op["reason"], "source": op.get("source")})
    safe_render_inputs(tree)
    edited = etree.tostring(tree, encoding="UTF-8", xml_declaration=True)
    for elem, field, old in reversed(undo):
        if field == "text":
            elem.text = old
        elif old is None:
            elem.attrib.pop(field, None)
        else:
            elem.set(field, old)
    if before != etree.tostring(tree, method="c14n", with_comments=True):
        raise ValueError("unexpected SVG document change")
    output_file.write_bytes(edited)
    return {"source_svg": str(input_file), "source_sha256": sha256(input_file),
            "output_sha256": sha256(output_file),
            "tree_verified_after_reversing_edits": True, "changes": receipts}


def safe_render_inputs(tree):
    from lxml import etree

    for elem in tree.getroot().iter():
        if not isinstance(elem.tag, str):
            continue
        name = etree.QName(elem.tag).localname
        if name in {"script", "foreignObject", "animate", "set", "animateTransform", "animateMotion"}:
            raise ValueError(f"SVG uses unsupported active content: {name}")
        for key, value in elem.attrib.items():
            attribute = etree.QName(key).localname
            if attribute.startswith("on"):
                raise ValueError("SVG event handlers are unsupported")
            if attribute in {"href", "src"} and not value.startswith(("#", "data:image/png;", "data:image/jpeg;")):
                raise ValueError("render requires a self-contained SVG with local fragment references")
        content = " ".join(elem.attrib.values())
        if name == "style":
            content += " " + (elem.text or "")
        if "@import" in content.lower() or any(not ref.strip().strip("\"'").startswith("#")
                                              for ref in re.findall(r"url\s*\(([^)]*)\)", content, re.I)):
            raise ValueError("SVG contains an external or unsupported CSS resource")


def pymupdf_module():
    try:
        import pymupdf
    except ImportError:
        try:
            import fitz as pymupdf
        except ImportError:
            return None
        if not hasattr(pymupdf, "VersionBind"):
            return None
    return pymupdf


def chromium_path():
    for alias in ("chromium", "chromium-browser", "google-chrome", "chrome", "msedge"):
        if binary := shutil.which(alias):
            return binary
    for variable in ("ProgramFiles", "ProgramFiles(x86)"):
        if root := os.environ.get(variable):
            for relative in ("Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe"):
                binary = Path(root) / relative
                if binary.is_file():
                    return str(binary)
    return None


def browser_pdf(browser, tree, pdf):
    from lxml import etree
    from matplotlib import get_data_path

    root = tree.getroot()
    dims = [root.get("width"), root.get("height")]
    unit_pattern = re.compile(r"(?:\d+(?:\.\d+)?|\.\d+)(px|pt|pc|mm|cm|in)?\Z", re.I)
    print_dims = []
    if not all(isinstance(v, str) and unit_pattern.fullmatch(v) for v in dims):
        viewbox = re.split(r"[\s,]+", root.get("viewBox", "").strip())
        if len(viewbox) != 4:
            raise ValueError("browser rendering requires absolute width/height or a viewBox")
        dims = [f"{float(v):g}px" for v in viewbox[2:]]
    for dim in dims:
        match = unit_pattern.fullmatch(dim)
        if not match or float(dim[:-len(match[1])] if match[1] else dim) <= 0:
            raise ValueError(f"invalid SVG dimension {dim!r}")
        print_dims.append(dim if match[1] else dim + "px")
    width, height = print_dims
    text_svg = etree.tostring(root, encoding="unicode")
    if "DejaVu Sans" in text_svg:
        fonts = []
        font_dir = Path(get_data_path()) / "fonts" / "ttf"
        for file, weight, style in (("DejaVuSans.ttf", 400, "normal"), ("DejaVuSans-Bold.ttf", 700, "normal"),
                                    ("DejaVuSans-Oblique.ttf", 400, "italic"),
                                    ("DejaVuSans-BoldOblique.ttf", 700, "italic")):
            font = base64.b64encode((font_dir / file).read_bytes()).decode("ascii")
            fonts.append("@font-face{font-family:'DejaVu Sans';"
                         f"font-weight:{weight};font-style:{style};src:url(data:font/ttf;base64,{font})}}")
    else:
        fonts = []
    html = (
        '<!doctype html><meta charset="utf-8"><style>'
        f'@page{{size:{width} {height};margin:0}}'
        '*{-webkit-print-color-adjust:exact;print-color-adjust:exact}'
        'html,body{margin:0;padding:0;overflow:hidden}'
        f'body>svg{{display:block;width:{width};height:{height}}}'
        + "".join(fonts) + "</style>" + text_svg
    )
    with tempfile.TemporaryDirectory(prefix="svg-print-") as folder:
        path = Path(folder) / "figure.html"
        path.write_text(html, encoding="utf-8")
        result = subprocess.run([browser, "--headless", "--disable-gpu", "--disable-extensions",
                                 "--no-first-run", "--no-default-browser-check",
                                 "--host-resolver-rules=MAP * ~NOTFOUND",
                                 f"--user-data-dir={Path(folder) / 'profile'}",
                                 "--no-pdf-header-footer", f"--print-to-pdf={pdf}", path.as_uri()],
                                check=False, timeout=60, capture_output=True)
        if result.returncode != 0 or not pdf.is_file():
            raise ValueError(f"{Path(browser).name} failed to print the SVG (exit {result.returncode})")
    return f"Chromium PDF ({Path(browser).name})"


def render_svg(svg, dpi, transparent, warnings):
    tree = parse_svg(svg)
    safe_render_inputs(tree)
    inkscape = shutil.which("inkscape")
    pdf, png = svg.with_suffix(".pdf"), svg.with_suffix(".png")
    pymupdf = pymupdf_module()
    if inkscape:
        subprocess.run([inkscape, str(svg), "--export-area-page", f"--export-filename={pdf}"],
                       check=True, timeout=120, capture_output=True, text=True)
        version = subprocess.check_output([inkscape, "--version"], timeout=15, text=True).strip()
        if pymupdf is None:
            background = "0" if transparent else "1"
            subprocess.run([inkscape, str(svg), "--export-area-page", f"--export-dpi={dpi}",
                            f"--export-background-opacity={background}", f"--export-filename={png}"],
                           check=True, timeout=120, capture_output=True, text=True)
            return version
    else:
        browser = chromium_path()
        version = None
        if browser:
            try:
                version = browser_pdf(browser, tree, pdf)
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                if pdf.is_file():
                    pdf.unlink()
                browser_error = str(exc)
        else:
            browser_error = "no Chromium binary found"
        if version is None:
            if pymupdf is None:
                raise ValueError(f"No SVG renderer is available ({browser_error}; PyMuPDF unavailable)")
            with pymupdf.open(stream=svg.read_bytes(), filetype="svg") as document:
                pdf.write_bytes(document.convert_to_pdf())
            version = f"PyMuPDF SVG renderer {pymupdf.VersionBind} ({browser_error})"
            warnings.append("PyMuPDF fallback may substitute SVG fonts. Compare the PDF/PNG "
                            "with the original SVG for font families, glyphs, and label positions.")
    if pymupdf is None:
        warnings.append("PyMuPDF unavailable; retained SVG/PDF and skipped raster preview")
        return version
    with pymupdf.open(pdf) as document:
        render_preview(document[0], png, dpi, transparent)
    return version


def render_preview(page, path, dpi, transparent):
    if page.rect.width * page.rect.height * (dpi / 72) ** 2 > 60_000_000:
        raise ValueError("raster export exceeds 60 megapixels")
    page.get_pixmap(dpi=dpi, alpha=transparent).save(str(path))


def inspected_file(path, ext, pymupdf):
    if ext == "svg":
        return inspect_svg(path)
    if ext in ("png", "tiff"):
        from PIL import Image

        with Image.open(path) as image:
            image.load()
            return {"pixels": list(image.size), "mode": image.mode,
                    "dpi": [float(value) for value in image.info["dpi"]] if image.info.get("dpi") else None,
                    "icc_profile": bool(image.info.get("icc_profile")),
                    "alpha_extrema": image.getchannel("A").getextrema() if "A" in image.mode else None}
    if pymupdf is None:
        raise ImportError("PyMuPDF unavailable; PDF internals were not inspected")
    with pymupdf.open(path) as pdf:
        if len(pdf) != 1:
            raise ValueError("expected a one-page PDF export")
        page = pdf[0]
        fonts = [{"name": name, "embedded": bool(xref and pdf.extract_font(xref)[-1])}
                 for xref, _, _, name, *_ in page.get_fonts()]
        return {"page_mm": [round(d * 25.4 / 72, 3) for d in (page.rect.width, page.rect.height)],
                "fonts": fonts, "extractable_text_chars": len(page.get_text().strip()),
                "raster_objects": len(page.get_images()), "color_space": "not_verified",
                "producer": pdf.metadata.get("producer")}


def report_exports(directory, warnings=None):
    pymupdf = pymupdf_module()
    reports = {}
    for path in sorted(directory.glob("figure.*")):
        ext = path.suffix.lstrip(".")
        if ext not in {"svg", "pdf", "png", "tiff"}:
            continue
        try:
            info = {"inspected": True, **inspected_file(path, ext, pymupdf)}
        except (ImportError, ValueError, OSError, RuntimeError, ElementTree.ParseError) as exc:
            info = {"inspected": False, "inspection_error": str(exc)}
            if warnings is not None:
                warnings.append(f"{ext.upper()}: {exc}")
        reports[ext] = {"path": path.name, **info, "sha256": sha256(path),
                        "bytes": path.stat().st_size}
    return reports


def svg_page_mm(svg_info):
    units = {"mm": 1, "cm": 10, "in": 25.4, "pt": 25.4/72, "pc": 25.4/6, "px": 25.4/96}
    mm = []
    for key in ("width", "height"):
        match = re.fullmatch(r"(\d+(?:\.\d+)?|\.\d+)(mm|cm|in|pt|pc|px)?", svg_info.get(key) or "")
        if not match:
            return None
        mm.append(float(match[1]) * units[match[2] or "px"])
    return mm


def semantic_digest(value):
    from json import dumps

    payload = dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
