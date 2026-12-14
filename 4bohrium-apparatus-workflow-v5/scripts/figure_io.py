"""Preserve original SVG objects on edit and inspect actual render outputs."""

import hashlib
import math
import re
import shutil
import struct
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.dom import Node, minidom
from xml.parsers.expat import ExpatError

SVG = "http://www.w3.org/2000/svg"
ACTIVE = {"script", "foreignobject", "iframe", "audio", "video", "animate", "animatemotion", "animatetransform", "set"}
EDITOR_ATTRIBUTES = set("""
    x y x1 y1 x2 y2 y3 x3 y4 x4 cx cy r rx ry width height viewBox
    transform d points fill fill-opacity stroke stroke-width stroke-opacity
    stroke-dasharray stroke-linecap stroke-linejoin opacity display visibility
    font-family font-size font-style font-weight text-anchor dominant-baseline
    dx dy rotate letter-spacing marker-start marker-mid marker-end
    clip-path mask class style
""".split())
GENERIC_FONTS = {"serif", "sans-serif", "monospace", "cursive", "fantasy", "system-ui",
                 "ui-serif", "ui-sans-serif", "ui-monospace", "ui-rounded", "math",
                 "emoji", "fangsong", "inherit", "initial", "unset", "revert", "revert-layer"}
FONT_SUFFIXES = {"", "mt", "ps", "psmt", "regular", "roman", "normal", "book", "medium",
                 "light", "extralight", "thin", "bold", "semibold", "demibold", "heavy",
                 "black", "extrabold", "italic", "oblique", "bolditalic", "boldoblique",
                 "semibolditalic", "lightitalic", "bookitalic", "regularmt", "italicmt",
                 "boldmt", "bolditalicmt", "boldobliquemt"}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def parse_svg(payload):
    try:
        doc = minidom.parseString(payload)
    except ExpatError as exc:
        raise ValueError(f"SVG XML parse error: {exc}") from exc
    root = doc.documentElement
    if root.localName != "svg" or root.namespaceURI != SVG:
        raise ValueError("expected an SVG root with the standard SVG namespace")
    if doc.doctype and doc.doctype.internalSubset:
        raise ValueError("SVG with an internal DTD is unsupported")
    return doc


def elements(node):
    return [child for child in node.childNodes if child.nodeType == Node.ELEMENT_NODE]


def id_index(doc):
    output = {}
    for element in doc.getElementsByTagName("*"):
        key = element.getAttribute("id")
        if key:
            if key in output:
                raise ValueError(f"ambiguous source, duplicate SVG id {key!r}")
            output[key] = element
    return output


def element_path(element):
    indices = []
    while element.parentNode.nodeType == Node.ELEMENT_NODE:
        indices.insert(0, elements(element.parentNode).index(element))
        element = element.parentNode
    return indices


def get_text(element):
    return "".join(child.data if child.nodeType in (Node.TEXT_NODE, Node.CDATA_SECTION_NODE)
                   else get_text(child) if child.nodeType == Node.ELEMENT_NODE else ""
                   for child in element.childNodes)


def inspect(source):
    doc = parse_svg(source.read_bytes())
    root = doc.documentElement
    id_index(doc)
    items = []
    for el in doc.getElementsByTagName("*"):
        el_id = el.getAttribute("id")
        if el_id or el.localName in {"text", "tspan"}:
            row = {"id": el_id or None, "tag": el.tagName, "path": element_path(el)}
            if el.localName in {"text", "tspan"}:
                row["text"] = get_text(el)
            if el.hasAttribute("transform"):
                row["transform"] = el.getAttribute("transform")
            items.append(row)
    return {"source": source.name, "sha256": digest(source),
            "canvas": {key: root.getAttribute(key) for key in ("width", "height", "viewBox")},
            "objects": items}


def target_for(doc, operation):
    index = id_index(doc)
    name = operation.get("id")
    if name is not None and name not in index:
        raise ValueError(f"source SVG has no object with id {name!r}")
    node = index[name] if name is not None else doc.documentElement
    if name is None and "path" not in operation:
        raise ValueError("edit requires an exact id or element path")
    for step in operation.get("path", []):
        children = elements(node)
        if type(step) is not int or not 0 <= step < len(children):
            raise ValueError(f"element path out of bounds at {step!r}")
        node = children[step]
    return node


def change_text(doc, node, value):
    if node.localName not in {"text", "tspan", "textPath", "title", "desc"}:
        raise ValueError("set_text requires a text-bearing SVG object")
    nested = [child for child in elements(node) if child.localName not in {"title", "desc"}]
    if nested or len([child for child in node.childNodes if child.nodeType in (Node.TEXT_NODE, Node.CDATA_SECTION_NODE)]) > 1:
        raise ValueError("text contains nested runs; target the exact tspan(s) or leaf text objects")
    before = get_text(node)
    for child in list(node.childNodes):
        if child.nodeType in (Node.TEXT_NODE, Node.CDATA_SECTION_NODE):
            node.removeChild(child)
    node.appendChild(doc.createTextNode(value))
    return before, value


def check_passive(doc):
    for node in doc.childNodes:
        if node.nodeType == Node.PROCESSING_INSTRUCTION_NODE and node.target != "xml":
            raise ValueError("SVG rendering with external processing instructions is unsupported")
    for el in doc.getElementsByTagName("*"):
        tag = el.localName.lower()
        if tag in ACTIVE:
            raise ValueError(f"SVG rendering with active element {tag!r} is unsupported")
        fragments = []
        for attr in el.attributes.values():
            local = (attr.localName or attr.name).lower()
            value = attr.value.strip()
            if local.startswith("on") or local == "base":
                raise ValueError(f"SVG rendering with {attr.name!r} is unsupported")
            if local in {"href", "src"} and value and not value.startswith("#"):
                if tag not in {"image", "feimage"} or not re.match(r"data:image/(png|jpeg|webp|gif);base64,", value, re.I):
                    raise ValueError(f"SVG has a nonlocal reference on <{tag}>; embed permitted images before export")
            fragments.append(value)
        if tag == "style":
            fragments.append(get_text(el))
        for value in fragments:
            if re.search(r"@import\b", value, re.I):
                raise ValueError("SVG CSS imports are unsupported")
            for match in re.finditer(r"url\(\s*([^)]*)\)", value, re.I):
                if not match.group(1).strip().strip("'\"").startswith("#"):
                    raise ValueError("SVG contains a nonlocal CSS reference")


def fragment(doc, node, markup):
    root = doc.documentElement
    if not isinstance(markup, str):
        raise ValueError("append_svg value must contain SVG markup")
    wrapper = doc.createElementNS(SVG, "svg")
    wrapper.setAttribute("xmlns", SVG)
    for attr in root.attributes.values():
        if attr.name.startswith("xmlns:"):
            wrapper.setAttribute(attr.name, attr.value)
    wrapped = wrapper.toxml().removesuffix("/>") + ">" + markup + "</svg>"
    parsed = parse_svg(wrapped.encode("utf-8"))
    check_passive(parsed)
    children = elements(parsed.documentElement)
    if not children:
        raise ValueError("append_svg requires at least one SVG element")
    for child in children:
        node.appendChild(doc.importNode(child, deep=True))
    id_index(doc)
    return None, [child.toxml() for child in children]


def unresolved_links(doc, ids):
    targets = set()
    for el in doc.getElementsByTagName("*"):
        values = []
        for attr in el.attributes.values():
            value = attr.value.strip()
            if attr.localName == "href" and value.startswith("#"):
                targets.add(value[1:])
            values.append(value)
        if el.localName == "style":
            values.append(get_text(el))
        for value in values:
            targets.update(re.findall(r"""url\(\s*['"]?#([^\s)'"]+)""", value, re.I))
    return targets - ids


def reference_warnings(sources):
    generic = {"见原文", "见论文", "全文", "原文", "论文", "见附件", "see paper",
               "full text", "see original", "see source", "unknown", "n/a", "tbd"}
    for key, source in sources.items():
        location = str(source["locator"]).strip().casefold().rstrip("。.")
        if not location or location in generic or location == str(source["file"]).casefold():
            yield f"source {key}: specify page/panel, paragraph, table cells or SVG ID"


def patch_svg(source, spec, output):
    if not isinstance(spec, dict):
        raise ValueError("edit spec must be a JSON object with sources and operations")
    sources = spec.get("sources", {})
    operations = spec.get("operations")
    if not isinstance(sources, dict):
        raise ValueError("edit spec sources must be an object keyed by source ID")
    if not isinstance(operations, list) or any(not isinstance(item, dict) for item in operations):
        raise ValueError("edit spec operations must be an array of objects")
    if source.resolve() == output.resolve() or (output.exists() and source.samefile(output)):
        raise ValueError("edit output must use a new path to preserve the original")
    if any(spec.get(k) for k in ("components", "connections", "nodes", "edges", "charts", "geometry", "regions", "labels")):
        raise ValueError("edit accepts operations, not drawing fields; use append_svg for new elements")
    original = source.read_bytes()
    fingerprint = hashlib.sha256(original).hexdigest()
    if "input_sha256" in spec and spec["input_sha256"] != fingerprint:
        raise ValueError("input_sha256 differs from the supplied original SVG; inspect the source again")
    doc = parse_svg(original)
    index = id_index(doc)
    before_object_ids = set(index)
    broken = unresolved_links(doc, before_object_ids)
    def subtree_hash(el):
        return hashlib.sha256(el.toxml(encoding="utf-8")).digest()
    prior = {key: subtree_hash(el) for key, el in index.items()}
    original_dom = subtree_hash(doc.documentElement)
    for key, value in sources.items():
        if not isinstance(value, dict) or not value.get("file") or not value.get("locator"):
            raise ValueError(f"source {key} needs file and locator")
    changes = []
    for operation in operations:
        refs = operation.get("refs")
        if not isinstance(refs, list) or not refs or any(ref not in sources for ref in refs):
            raise ValueError("each edit needs refs to declared sources")
        node = target_for(doc, operation)
        actual_path = element_path(node)
        action = operation["op"]
        value = operation.get("value")
        if action == "set_text":
            if not isinstance(value, str):
                raise ValueError("set_text value must be a string")
            before, after = change_text(doc, node, value)
        elif action == "set_attr":
            key = operation["attr"]
            if key not in EDITOR_ATTRIBUTES or isinstance(value, (list, dict, bool)):
                raise ValueError(f"unsupported attribute edit {key!r}")
            before = node.getAttribute(key) if node.hasAttribute(key) else None
            if value is None:
                if node.hasAttribute(key):
                    node.removeAttribute(key)
                after = None
            else:
                after = str(value)
                node.setAttribute(key, after)
        elif action == "append_svg":
            before, after = fragment(doc, node, value)
        elif action == "remove":
            if node is doc.documentElement:
                raise ValueError("cannot remove the SVG root")
            before, after = node.toxml(), None
            node.parentNode.removeChild(node)
        else:
            raise ValueError(f"unsupported edit action {action!r}")
        changes.append({**operation, "tag": node.tagName, "resolved_path": actual_path,
                        "before": before, "after": after,
                        "changed": before != after})
    if not changes:
        raise ValueError("edit specification contains no operations")
    check_passive(doc)
    final = id_index(doc)
    after_object_ids = set(final)
    lost = unresolved_links(doc, after_object_ids) - broken
    if lost:
        raise ValueError(f"edit breaks local SVG references: {sorted(lost)}")
    if subtree_hash(doc.documentElement) == original_dom:
        raise ValueError("no effective change to the original SVG; check targets and values")
    changed = sorted(key for key in before_object_ids & after_object_ids
                     if prior[key] != subtree_hash(final[key]))
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(doc.toxml(encoding="utf-8"))
    return {"version": spec.get("version", "1"), "input": source.name, "input_sha256": fingerprint,
            "changed_subtrees": changed,
            "unchanged_subtrees": sorted((before_object_ids & after_object_ids) - set(changed)),
            "warnings": list(reference_warnings(sources)),
            "source": output.name, "sha256": digest(output), "sources": sources, "changes": changes,
            "retained_ids": sorted(before_object_ids & after_object_ids),
            "added_ids": sorted(after_object_ids - before_object_ids),
            "removed_ids": sorted(before_object_ids - after_object_ids),
            "uncertainties": spec.get("uncertainties", [])}


def run(command):
    process = subprocess.run(command, capture_output=True, text=True, encoding="utf-8",
                             errors="replace", timeout=60, check=False)
    if process.returncode:
        raise ValueError(f"{Path(command[0]).name}: {(process.stderr or process.stdout).strip()[-1200:]}")
    return process.stdout


def mm(value):
    matched = re.fullmatch(r"\s*(\d+(?:\.\d+)?|\.\d+)(?:([eE][+-]?\d+))?\s*(mm|cm|in|pt|px)?\s*", value)
    if not matched:
        return None
    base, exponent, unit = matched.groups()
    size = float(base + (exponent or "")) * {None: 25.4 / 96, "px": 25.4 / 96, "mm": 1,
                                            "cm": 10, "in": 25.4, "pt": 25.4 / 72}[unit]
    return size if math.isfinite(size) and size > 0 else None


def render_canvas(doc):
    root = doc.documentElement
    width, height = (mm(root.getAttribute(name)) for name in ("width", "height"))
    if width and height:
        return width, height, "svg_dimensions"
    try:
        _, _, view_width, view_height = map(float, re.split(r"[\s,]+", root.getAttribute("viewBox").strip()))
    except ValueError as exc:
        raise ValueError("SVG needs positive absolute width and height or a usable viewBox") from exc
    if not all(math.isfinite(n) and n > 0 for n in (view_width, view_height)):
        raise ValueError("SVG viewBox dimensions must be positive and finite")
    if width:
        height = width * view_height / view_width
    elif height:
        width = height * view_width / view_height
    else:
        width, height = (n * 25.4 / 96 for n in (view_width, view_height))
    root.setAttribute("width", f"{width:.10g}mm")
    root.setAttribute("height", f"{height:.10g}mm")
    return width, height, "viewBox"


def parse_png(path):
    metrics = {}
    with path.open("rb") as stream:
        if stream.read(8) != b"\x89PNG\r\n\x1a\n":
            raise ValueError("invalid PNG signature")
        while header := stream.read(8):
            length, kind = struct.unpack(">I4s", header)
            if kind == b"IHDR":
                width, height, depth, mode, *_ = struct.unpack(">IIBBBBB", stream.read(length))
                metrics.update(width_px=width, height_px=height, bit_depth=depth,
                               has_alpha_channel=mode in {4, 6}, has_transparency=mode in {4, 6},
                               color_model={0: "gray", 2: "RGB", 3: "indexed", 4: "gray+alpha", 6: "RGBA"}.get(mode))
            elif kind == b"tRNS":
                metrics["has_transparency"] = True
                stream.seek(length, 1)
            elif kind == b"pHYs":
                x, y, units = struct.unpack(">IIB", stream.read(length))
                if units == 1:
                    metrics["dpi"] = [round(x * 0.0254, 3), round(y * 0.0254, 3)]
            elif kind in {b"iCCP", b"sRGB"}:
                metrics["color_profile_chunk"] = kind.decode()
                stream.seek(length, 1)
            else:
                stream.seek(length, 1)
            stream.seek(4, 1)
            if kind == b"IEND":
                return metrics
    raise ValueError("PNG has no end chunk")


def pdf_metrics(path, fitz):
    if fitz is not None:
        with fitz.open(path) as doc:
            if len(doc) != 1:
                raise ValueError(f"expected 1 PDF page, found {len(doc)}")
            page = doc[0]
            fonts = []
            for item in dict.fromkeys(page.get_fonts()):
                xref, _, kind, name, *_ = item
                payload = doc.extract_font(xref)[3] if xref else b""
                fonts.append({"name": name, "type": kind, "embedded": bool(payload) or kind == "Type3"})
            return {"size_mm": [page.rect.width * 25.4 / 72, page.rect.height * 25.4 / 72],
                    "fonts": fonts, "selectable_text_characters": len(page.get_text().strip()),
                    "color_space": "not_verified"}
    check = {"size_mm": None, "fonts": None, "selectable_text_characters": None, "color_space": "not_verified"}
    if executable := shutil.which("pdfinfo"):
        data = run([executable, str(path)])
        size = re.search(r"Page size:\s*([\d.]+) x ([\d.]+) pts", data)
        if size:
            check["size_mm"] = [float(value) * 25.4 / 72 for value in size.groups()]
    if executable := shutil.which("pdffonts"):
        check["fonts"] = []
        for line in run([executable, str(path)]).splitlines()[2:]:
            fields = line.split()
            if len(fields) >= 7:
                check["fonts"].append({"name": fields[0], "embedded": fields[-5] == "yes"})
    if executable := shutil.which("pdftotext"):
        check["selectable_text_characters"] = len(run([executable, str(path), "-"]).strip())
    return check


def declared_families(doc):
    """Collect the primary family of text runs with explicit SVG attributes or inline CSS."""
    names = set()
    limitations = set()
    generic_used = False
    found_text = False

    def scan(node, inherited="", textual=False):
        nonlocal generic_used, found_text
        tag = node.localName.lower()
        if tag in {"style", "title", "desc", "metadata"}:
            if tag == "style" and re.search(r"\bfont(?:-family)?\s*:", get_text(node), re.I):
                limitations.add("SVG stylesheet font rules require an explicit --expect-font list")
            return
        inline = node.getAttribute("style")
        family = node.getAttribute("font-family") or inherited
        declarations = list(re.finditer(r"(?:^|;)\s*(font-family|font)\s*:\s*([^;]+)", inline, re.I))
        if declarations:
            rule = declarations[-1]
            if rule[1].lower() == "font":
                limitations.add("SVG inline font shorthand requires an explicit --expect-font list")
            else:
                family = re.sub(r"\s*!important\s*$", "", rule[2], flags=re.I)
        textual = textual or tag in {"text", "tspan", "textpath"}
        if textual and any(child.nodeType in (Node.TEXT_NODE, Node.CDATA_SECTION_NODE) and child.data.strip()
                           for child in node.childNodes):
            found_text = True
            primary = family.split(",", 1)[0].strip().strip("'\"")
            if not primary or primary.casefold() in GENERIC_FONTS:
                generic_used = True
            else:
                names.add(primary)
        for child in elements(node):
            scan(child, family, textual)

    scan(doc.documentElement)
    return sorted(names), generic_used, sorted(limitations) if found_text else []


def font_key(name):
    return "".join(ch for ch in re.sub(r"^[A-Z]{6}\+", "", name).casefold() if ch.isalnum())


def font_matches(name, family):
    name_key = font_key(name)
    family_key = font_key(family)
    if name_key == family_key:
        return True
    if not family_key or not name_key.startswith(family_key):
        return False
    suffix = name_key[len(family_key):]
    return suffix in FONT_SUFFIXES or any(suffix == "ps" + style + "mt" for style in
                                         ("", "regular", "italic", "bold", "bolditalic"))


def font_identity(fonts, expected, generic_used, limitations):
    observed = sorted({item["name"] for item in fonts or []})
    result = {"expected_families": expected, "observed_fonts": observed,
              "missing_families": [], "unmatched_fonts": [], "limitations": limitations}
    if limitations:
        result["status"] = "unverified"
    elif not expected:
        result["status"] = "not_requested"
    elif not observed:
        result["status"] = "unverified"
    else:
        result["missing_families"] = [family for family in expected
                                     if not any(font_matches(name, family) for name in observed)]
        result["unmatched_fonts"] = [name for name in observed
                                     if not any(font_matches(name, family) for family in expected)]
        if result["missing_families"]:
            result["status"] = "mismatch"
        elif result["unmatched_fonts"]:
            result["status"] = "unverified" if generic_used else "mismatch"
        else:
            result["status"] = "match"
    return result


def flatten_png(path, color, dpi):
    try:
        from PIL import Image
    except ImportError as exc:
        raise ValueError("RGB flattening requires Pillow") from exc
    color_rgb = tuple(int(color[i:i+2], 16) for i in (1, 3, 5))
    flattened = path.with_name("flattened.png")
    with Image.open(path) as original:
        with original.convert("RGBA") as rgba, Image.new("RGBA", rgba.size, (*color_rgb, 255)) as background:
            background.alpha_composite(rgba)
            with background.convert("RGB") as rgb:
                # Only carry RGB profiles to RGB output. Other profiles require a color-managed conversion.
                profile = original.info.get("icc_profile") if original.mode in {"RGB", "RGBA"} else None
                rgb.save(flattened, dpi=(dpi, dpi), icc_profile=profile)
    flattened.replace(path)


def write_fitz_pdf(fitz, doc, destination, size_mm):
    # MuPDF treats unitless root dimensions as points. Fix the render copy's CSS-pixel scale.
    width, height = size_mm
    if width and height:
        doc = doc.cloneNode(deep=True)
        root = doc.documentElement
        root.setAttribute("width", f"{width:.10g}mm")
        root.setAttribute("height", f"{height:.10g}mm")
        if not root.getAttribute("viewBox").strip():
            px_w, px_h = width * 96 / 25.4, height * 96 / 25.4
            root.setAttribute("viewBox", f"0 0 {px_w:.10g} {px_h:.10g}")
    with fitz.open(stream=doc.toxml(encoding="utf-8"), filetype="svg") as opened:
        destination.write_bytes(opened.convert_to_pdf())


def export(source, prefix, formats, dpi, require_fonts, *, expected_fonts=(), require_rgb=False, flatten_rgb=None):
    if not formats or set(formats) - {"pdf", "png", "tiff", "eps"}:
        raise ValueError("formats must be chosen from pdf,png,tiff,eps")
    if not 1 <= dpi <= 4800:
        raise ValueError("dpi must be between 1 and 4800")
    if flatten_rgb is not None and not re.fullmatch(r"#[\da-fA-F]{6}", flatten_rgb):
        raise ValueError("--flatten-rgb must be a six-digit hex RGB color, such as #FFFFFF")
    requested_fonts = list(dict.fromkeys(name.strip() for name in expected_fonts))
    if requested_fonts and ("pdf" not in formats or any(
            not name or "," in name or name.casefold() in GENERIC_FONTS for name in requested_fonts)):
        raise ValueError("--expect-font requires PDF output and concrete font family names")
    if (require_rgb or flatten_rgb) and not set(formats) & {"png", "tiff"}:
        raise ValueError("RGB raster options require PNG or TIFF output")
    doc = parse_svg(source.read_bytes())
    check_passive(doc)
    prefix.parent.mkdir(parents=True, exist_ok=True)
    width_mm, height_mm, size_basis = render_canvas(doc)
    has_text = any(el.localName == "text" and get_text(el).strip() for el in doc.getElementsByTagName("*"))
    declared, generic_used, limitations = declared_families(doc) if "pdf" in formats else ([], False, [])
    inkscape = shutil.which("inkscape")
    try:
        import cairosvg
    except (ImportError, OSError):
        cairosvg = None
    try:
        import pymupdf as fitz
    except ImportError:
        fitz = None
    record = {"source": source.name, "sha256": digest(source), "requested": formats, "requested_dpi": dpi,
              "source_size_mm": [width_mm, height_mm], "size_basis": size_basis,
              "editable_text_objects_present": has_text,
              "status": "success", "outputs": {}, "errors": {}, "notes": [], "warnings": [],
              "rgb_required_for_raster": require_rgb or bool(flatten_rgb), "raster_background": flatten_rgb}
    try:
        record["renderer"] = run([inkscape, "--version"]).strip() if inkscape else (
            f"CairoSVG {cairosvg.__version__}" if cairosvg is not None else (
                f"PyMuPDF {fitz.VersionBind}" if fitz is not None else None))
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        record["notes"].append(str(exc))
        inkscape = None
        record["renderer"] = (f"CairoSVG {cairosvg.__version__}" if cairosvg is not None else
                              f"PyMuPDF {fitz.VersionBind}" if fitz is not None else None)
    if not inkscape and cairosvg is None and fitz is not None:
        record["notes"].append("PyMuPDF SVG rendering may substitute fonts or omit SVG effects. Inspect this preview against the source.")

    if not inkscape and cairosvg is None and fitz is None:
        import svgbridge
        return svgbridge.export(source, prefix, formats, dpi, record, doc, width_mm, height_mm,
                                require_fonts=require_fonts, expected_fonts=requested_fonts or declared,
                                explicit_fonts=bool(requested_fonts), generic_used=generic_used,
                                font_limitations=[] if requested_fonts else limitations)

    with TemporaryDirectory(prefix="figure-", dir=prefix.parent) as temporary:
        work = Path(temporary).resolve()
        render_source = source.resolve()
        if size_basis == "viewBox":
            render_source = work / "render-source.svg"
            render_source.write_bytes(doc.toxml(encoding="utf-8"))
        temp_pdf, temp_png = work / "figure.pdf", work / "figure.png"
        metrics = None
        if "pdf" in formats or (not inkscape and any(kind in formats for kind in ("png", "tiff"))):
            try:
                if inkscape:
                    run([inkscape, str(render_source), "--export-area-page", f"--export-filename={temp_pdf}"])
                elif cairosvg is not None:
                    cairosvg.svg2pdf(bytestring=render_source.read_bytes(), write_to=str(temp_pdf))
                elif fitz is not None:
                    write_fitz_pdf(fitz, doc, temp_pdf, (width_mm, height_mm))
                else:
                    raise ValueError("requires Inkscape, CairoSVG or PyMuPDF")
                metrics = pdf_metrics(temp_pdf, fitz)
            except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
                record["errors"]["pdf_render"] = str(exc)
        check_size = metrics["size_mm"] if metrics and metrics["size_mm"] else [width_mm, height_mm]
        if all(check_size) and math_product_px(check_size, dpi) > 80_000_000 and any(f in formats for f in ("png", "tiff")):
            record["errors"]["raster_size"] = "requested raster exceeds 80 million pixels"
        png_metrics = None
        if any(kind in formats for kind in ("png", "tiff")) and "raster_size" not in record["errors"]:
            try:
                if inkscape and all(check_size):
                    run([inkscape, str(render_source), "--export-area-page", f"--export-dpi={dpi}",
                         f"--export-filename={temp_png}"])
                elif cairosvg is not None and all(check_size):
                    try:
                        from PIL import Image
                    except ImportError as exc:
                        raise ValueError("CairoSVG PNG DPI metadata requires Pillow") from exc
                    raw_png = work / "cairo.png"
                    w, h = (round(s * dpi / 25.4) for s in check_size)
                    cairosvg.svg2png(bytestring=render_source.read_bytes(), write_to=str(raw_png),
                                    output_width=w, output_height=h)
                    with Image.open(raw_png) as image:
                        image.save(temp_png, dpi=(dpi, dpi))
                elif fitz is not None:
                    if not temp_pdf.exists():
                        write_fitz_pdf(fitz, doc, temp_pdf, (width_mm, height_mm))
                    with fitz.open(temp_pdf) as pdf:
                        page = pdf[0]
                        if page.rect.width * page.rect.height * (dpi / 72) ** 2 > 80_000_000:
                            raise ValueError("requested raster exceeds 80 million pixels")
                        page.get_pixmap(dpi=dpi, alpha=True).save(temp_png)
                else:
                    raise ValueError("requires a resolvable canvas and Inkscape or CairoSVG, or PyMuPDF")
                if flatten_rgb:
                    flatten_png(temp_png, flatten_rgb, dpi)
                png_metrics = parse_png(temp_png)
            except (OSError, ValueError, RuntimeError, struct.error, subprocess.TimeoutExpired) as exc:
                record["errors"]["png_render"] = str(exc)
        for kind in formats:
            target = prefix.parent / f"{prefix.name}.{kind}"
            try:
                if kind == "pdf":
                    if metrics is None:
                        raise ValueError("PDF unavailable")
                    pending, actual = temp_pdf, metrics
                elif kind == "png":
                    if png_metrics is None:
                        raise ValueError("PNG unavailable")
                    pending, actual = temp_png, png_metrics
                elif kind == "tiff":
                    if png_metrics is None:
                        raise ValueError("PNG intermediate unavailable")
                    pending = work / "figure.tiff"
                    try:
                        from PIL import Image
                    except ImportError as exc:
                        raise ValueError("TIFF requires Pillow") from exc
                    with Image.open(temp_png) as im:
                        im.save(pending, dpi=(dpi, dpi), compression="raw")
                    with Image.open(pending) as im:
                        tiff_dpi = im.info.get("dpi")
                        alpha = "A" in (band.upper() for band in im.getbands())
                        actual = {"width_px": im.width, "height_px": im.height, "color_model": im.mode,
                                  "has_alpha_channel": alpha, "has_transparency": alpha or "transparency" in im.info,
                                  "dpi": list(map(float, tiff_dpi)) if tiff_dpi else None}
                else:
                    if not inkscape:
                        raise ValueError("EPS requires Inkscape")
                    pending = work / "figure.eps"
                    run([inkscape, str(render_source), "--export-area-page", f"--export-filename={pending}"])
                    eps_head = pending.read_bytes()[:8192]
                    bounding_box = re.search(rb"^%%BoundingBox:\s*(-?\d+)\s+(-?\d+)\s+(-?\d+)\s+(-?\d+)",
                                             eps_head, flags=re.M)
                    actual = {"bounding_box_pt": list(map(int, bounding_box.groups())) if bounding_box else None,
                              "fonts": None, "color_space": "not_verified"}
                shutil.copyfile(pending, target)
                record["outputs"][kind] = {"file": target.name, "sha256": digest(target), **actual}
                if kind == "pdf":
                    identity = font_identity(actual["fonts"], requested_fonts or declared,
                                             generic_used and not requested_fonts, [] if requested_fonts else limitations)
                    record["outputs"][kind]["font_identity"] = identity
                    pdf_checks(record, actual, width_mm, height_mm, has_text, require_fonts, identity, bool(requested_fonts))
                if kind in {"png", "tiff"}:
                    raster_checks(record, kind, actual, width_mm, height_mm, dpi, require_rgb or bool(flatten_rgb))
            except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
                record["errors"][kind] = str(exc)
    if record["errors"]:
        record["status"] = "partial" if record["outputs"] else "failed"
    return record


def math_product_px(size, dpi):
    return size[0] * size[1] * (dpi / 25.4) ** 2


def pdf_checks(record, actual, width_mm, height_mm, has_text, require_fonts, identity, explicit_expected):
    if all((width_mm, height_mm)) and actual["size_mm"] and any(
        abs(found - expected) > 0.15 for found, expected in zip(actual["size_mm"], [width_mm, height_mm])
    ):
        record["errors"]["pdf_dimensions"] = "exported physical size differs from SVG"
    if has_text and actual["selectable_text_characters"] == 0:
        record["notes"].append("PDF exported without selectable text; SVG retains editable text")
    fonts = actual["fonts"]
    if require_fonts and ((has_text and not fonts) or fonts is None or any(not item["embedded"] for item in fonts)):
        record["errors"]["pdf_fonts"] = "could not verify that the target PDF contains embedded fonts"
    if identity["status"] in {"mismatch", "unverified"}:
        detail = (f"PDF font identity {identity['status']}: expected {identity['expected_families']}, "
                  f"observed {identity['observed_fonts']}")
        if identity["limitations"]:
            detail += ". " + ". ".join(identity["limitations"])
        if require_fonts or explicit_expected:
            record["errors"]["pdf_font_identity"] = detail
        else:
            record["warnings"].append(detail)


def raster_checks(record, kind, actual, width_mm, height_mm, dpi, require_rgb):
    if not actual.get("dpi") or any(abs(found - dpi) > 0.1 for found in actual["dpi"]):
        record["errors"][f"{kind}_dpi"] = "exported DPI missing or differs from request"
    if all((width_mm, height_mm)) and any(
        abs(found - expected * dpi / 25.4) > 1.1
        for found, expected in zip((actual["width_px"], actual["height_px"]), (width_mm, height_mm))
    ):
        record["errors"][f"{kind}_dimensions"] = "exported pixels differ from physical size and DPI"
    if require_rgb and (actual["color_model"] != "RGB" or actual["has_transparency"]):
        record["errors"][f"{kind}_color"] = f"expected opaque RGB, found {actual['color_model']}"
    elif actual["has_transparency"]:
        record["warnings"].append(f"{kind.upper()} stores alpha or transparency. Use --flatten-rgb if opaque RGB is required.")
