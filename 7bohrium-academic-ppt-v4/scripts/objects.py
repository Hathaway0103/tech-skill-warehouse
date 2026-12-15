"""Native PowerPoint objects and source-bound visuals."""
import csv
import hashlib
import io
import math
import re

from PIL import Image
from pptx.chart.data import CategoryChartData
from pptx.enum.text import MSO_AUTO_SIZE
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.oxml.ns import qn
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Inches, Pt


def sha(data):
    return hashlib.sha256(data).hexdigest()


def geometry(shape):
    return [round(v / 914400, 4) if v is not None else None
            for v in (shape.left, shape.top, shape.width, shape.height)]


def describe(shape):
    info = {"id": shape.shape_id, "name": shape.name, "kind": str(shape.shape_type),
            "box_inches": geometry(shape)}
    if shape.is_placeholder:
        info["slot"] = shape.placeholder_format.idx
        info["slot_type"] = str(shape.placeholder_format.type)
    if shape.has_text_frame:
        info["text_xml_sha256"] = sha(shape.text_frame._txBody.xml.encode())
        info["text"] = shape.text
        info["runs"] = [[r.text for r in p.runs] for p in shape.text_frame.paragraphs]
    if shape.has_table:
        info["cells"] = [[c.text for c in row.cells] for row in shape.table.rows]
    if shape.has_chart:
        info["chart_part_sha256"] = sha(shape.chart.part.blob)
    if shape._element.tag == qn("p:pic"):
        info["image_sha256"] = sha(shape.image.blob)
    if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
        info["children"] = [describe(child) for child in shape.shapes]
    return info


def text_into(frame, text, style, allow_empty=False):
    if not isinstance(text, str) or not (text.strip() or allow_empty):
        raise ValueError("empty or non-string slide text")
    frame.text = text
    frame.word_wrap = True
    frame.auto_size = MSO_AUTO_SIZE.TEXT_TO_FIT_SHAPE
    for paragraph in frame.paragraphs:
        for run in paragraph.runs:
            style_run(run, style)


def style_run(run, style):
    if "pt" in style:
        run.font.size = Pt(style["pt"])
    if "color" in style:
        run.font.color.rgb = RGBColor.from_string(style["color"])
    if "bold" in style:
        run.font.bold = style["bold"]
    if "font" in style:
        run.font.name = style["font"]
        props = run._r.get_or_add_rPr()
        ea = props.find(qn("a:ea"))
        if ea is None:
            ea = OxmlElement("a:ea")
            props.insert_element_before(ea, "a:cs", "a:sym", "a:hlinkClick", "a:hlinkMouseOver")
        ea.set("typeface", style["font"])


def slot_or_box(slide, item, size):
    if ("slot" in item) == ("box" in item):
        raise ValueError("select exactly one layout slot or box [x,y,w,h] in inches")
    if "slot" in item:
        target = slide.placeholders[item["slot"]]
        box = (target.left, target.top, target.width, target.height)
    else:
        target = None
        box = tuple(Inches(v) for v in item["box"])
    x, y, w, h = box
    if min(x, y) < 0 or min(w, h) <= 0 or x+w > size[0]+2 or y+h > size[1]+2:
        raise ValueError(f"object outside slide bounds: {box}")
    return target, box


def csv_content(base, spec):
    path = (base / spec["csv"]).resolve()
    raw = path.read_bytes()
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""),
                            delimiter=spec.get("delimiter", ","))
    if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
        raise ValueError(f"empty or duplicate column headings in {path}")
    columns = spec["columns"] if "columns" in spec else [spec["category"], *spec["series"]]
    absent = set(columns) - set(reader.fieldnames)
    if absent:
        raise ValueError(f"{path.name}: missing columns {sorted(absent)}")
    rows, lines, warnings = [], [], []
    for row in reader:
        number = reader.line_num
        if not any(str(row.get(k) or "").strip() for k in reader.fieldnames):
            warnings.append(f"CSV row {number} is empty")
            continue
        for col in columns:
            if row.get(col) is None:
                raise ValueError(f"CSV row {number} missing required column {col}")
        rows.append(row)
        lines.append(number)
    if not rows:
        raise ValueError(f"no data rows in {path.name}")
    return rows, {"file": str(path), "sha256": sha(raw), "rows": len(rows), "row_numbers":lines,
                  "headers": reader.fieldnames, "warnings": warnings}


CHARTS = {"column": XL_CHART_TYPE.COLUMN_CLUSTERED, "bar": XL_CHART_TYPE.BAR_CLUSTERED,
          "line": XL_CHART_TYPE.LINE_MARKERS}


def chart_data(base, spec):
    rows, record = csv_content(base, spec)
    series, category = spec["series"], spec["category"]
    if not series:
        raise ValueError("chart needs at least one series")
    kept, line_numbers, missing = [], [], []
    for row, number in zip(rows, record["row_numbers"]):
        bad = []
        if not row[category].strip():
            bad.append(category)
        for col in series:
            try:
                if not math.isfinite(float(row[col])):
                    bad.append(col)
            except ValueError:
                bad.append(col)
        if bad:
            for col in bad:
                missing.append({"row":number,"column":col,"raw":row[col],"category":row[category]})
                record["warnings"].append(f"CSV row {number} column {col}={row[col]!r}; paired category omitted")
        else:
            kept.append(row)
            line_numbers.append(number)
    if not kept:
        raise ValueError("no complete chart categories: " + "; ".join(record["warnings"]))
    rows = kept
    record.update(missing=missing, plotted_rows=line_numbers, number_format=spec.get("number_format","General"))
    record["delimiter"] = spec.get("delimiter",",")
    data = CategoryChartData()
    data.categories = [r[category] for r in rows]
    for key in series:
        values = [float(r[key]) for r in rows]
        data.add_series(key, values, number_format=spec.get("number_format", "General"))
    record.update(category=category, series=series, unit=spec.get("unit"), values=[[r[k] for k in [category,*series]] for r in rows])
    return data, record


def picture_data(base, item):
    path = (base / item["file"]).resolve()
    raw = path.read_bytes()
    record = {"file": str(path), "sha256": sha(raw)}
    if path.suffix.lower() == ".pdf":
        try:
            import pymupdf
        except ImportError as exc:
            raise ValueError("PDF crop requires PyMuPDF; provide the located figure as a PNG instead") from exc
        with pymupdf.open(stream=raw, filetype="pdf") as pdf:
            page_no = item["pdf_page"]
            if not 1 <= page_no <= len(pdf):
                raise ValueError("PDF page out of range (one-based)")
            page = pdf[page_no - 1]
            area = pymupdf.Rect(item["clip_pt"]) if "clip_pt" in item else page.rect
            if area.is_empty or not page.rect.contains(area):
                raise ValueError("PDF figure clip is outside the source page")
            raw = page.get_pixmap(clip=area, dpi=180, alpha=False).tobytes("png")
            record.update(pdf_page=page_no, clip_pt=list(area))
    with Image.open(io.BytesIO(raw)) as im:
        return raw, im.size, record


def insert(slide, item, base, size):
    target, box = slot_or_box(slide, item, size)
    kind = item["kind"]
    record = {}
    if kind == "text":
        shape = target if target is not None else slide.shapes.add_textbox(*box)
        if not shape.has_text_frame:
            raise ValueError("slot has no text frame")
        text_into(shape.text_frame, item["text"], item)
    elif kind == "chart":
        data, record = chart_data(base, item)
        shape = slide.shapes.add_chart(CHARTS[item["chart"]], *box, data)
        chart = shape.chart
        chart.has_legend = len(item["series"]) > 1
        if chart.has_legend:
            chart.legend.position = XL_LEGEND_POSITION.BOTTOM
            chart.legend.include_in_layout = False
        chart.value_axis.has_title = True
        chart.value_axis.axis_title.text_frame.text = item["unit"]
        if item["chart"] in {"bar","column"} and all(
                float(v) >= 0 for row in record["values"] for v in row[1:]):
            chart.value_axis.minimum_scale = 0
        chart.chart_style = item.get("chart_style", 2)
        if "gridlines" in item:
            chart.value_axis.has_major_gridlines = item["gridlines"]
        if item.get("data_labels"):
            plot = chart.plots[0]
            plot.has_data_labels = True
            labels = plot.data_labels
            labels.show_value = True
            labels.number_format = item.get("number_format","General")
            labels.font.size = Pt(item.get("label_pt",14))
    elif kind == "table":
        rows, record = csv_content(base, item)
        cols = item["columns"]
        shape = slide.shapes.add_table(len(rows)+1, len(cols), *box)
        for col, key in enumerate(cols):
            for row, value in enumerate([key] + [r[key] for r in rows]):
                text_into(shape.table.cell(row,col).text_frame, value, item, allow_empty=True)
                if not value.strip():
                    record["warnings"].append(f"table cell [{row},{col}] is empty (CSV row {record['row_numbers'][row-1]}, {key})")
        record.update(columns=cols, delimiter=item.get("delimiter",","))
    elif kind == "picture":
        data, (width,height), record = picture_data(base, item)
        x,y,w,h = box
        scale = min(w/width, h/height)
        pw,ph = round(width*scale),round(height*scale)
        shape = slide.shapes.add_picture(io.BytesIO(data), x+(w-pw)//2, y+(h-ph)//2, pw, ph)
    else:
        raise ValueError(f"unknown object kind {kind}")
    if target is not None and shape is not target:
        if target._element.tag != qn("p:sp") or (target.has_text_frame and target.text.strip()):
            raise ValueError("visual would replace a populated slot; select a free region")
        # Transfer the original p:ph and position in z-order, retaining its local object ID.
        shape._element._nvXxPr.cNvPr.id = target.shape_id
        shape.name = target.name
        target._replace_placeholder_with(shape._element)
    if "name" in item:
        shape.name = item["name"]
    record.update(object_id=shape.shape_id, name=shape.name, kind=kind)
    return record


def revise(slide, change, base, size):
    shape = next((s for s in slide.shapes if s.shape_id == change["id"]), None)
    if shape is None:
        raise ValueError(f"object ID {change['id']} missing on starting slide")
    kind = change["kind"]
    record = {"object_id": shape.shape_id, "kind": kind, "name": shape.name}
    if kind == "delete":
        if slide._element.xpath(f".//p:spTgt[@spid='{shape.shape_id}']"):
            raise ValueError("object is an animation target; adjust timing in an Office editor first")
        shape._element.getparent().remove(shape._element)
        record["warnings"] = ["object removed; review its source links"]
    elif kind == "move":
        _, box = slot_or_box(slide, {"box": change["box"]}, size)
        shape.left, shape.top, shape.width, shape.height = box
    elif kind in ("replace_run", "restyle"):
        frame = shape.table.cell(*change["cell"]).text_frame if shape.has_table else shape.text_frame
        runs = [(p,r,run) for p,para in enumerate(frame.paragraphs) for r,run in enumerate(para.runs)]
        if kind == "replace_run" and change.get("match") == "regex":
            pattern = re.compile(change["pattern"])
            matches = [(p,r,run) for p,r,run in runs if pattern.search(run.text)]
            if len(matches) != 1:
                raise ValueError(f"regex needs one matching run; matches: {[(p,r) for p,r,_ in matches]}")
            p,r,run = matches[0]
            before = run.text
            run.text = pattern.sub(change["after"], before)
            record.update(before=before, after=run.text, run=[p,r])
        elif kind == "replace_run":
            p,r = change["run"]
            if min(p,r) < 0:
                raise ValueError("negative run index")
            run = frame.paragraphs[p].runs[r]
            if run.text != change["before"]:
                raise ValueError(f"stale text on object {shape.shape_id}: {run.text!r}")
            run.text = change["after"]
            record.update(before=change["before"], after=run.text, run=[p,r])
        else:
            selected = [run for p,r,run in runs if "run" not in change or [p,r]==change["run"]]
            if not selected or not {"font","pt","bold","color"}.intersection(change):
                raise ValueError("restyle needs an existing run and at least one style attribute")
            for run in selected:
                style_run(run, change)
    elif kind == "replace_chart":
        if not shape.has_chart or shape.chart.chart_type not in CHARTS.values() or len(shape.chart.plots) != 1:
            raise ValueError("requires a single-plot category chart")
        data, binding = chart_data(base, change)
        shape.chart.replace_data(data)
        record.update(binding)
        if "unit" in change:
            shape.chart.value_axis.has_title = True
            shape.chart.value_axis.axis_title.text_frame.text = change["unit"]
    elif kind == "replace_picture":
        if not shape._element.xpath(".//a:blip") or not hasattr(shape, "image"):
            raise ValueError("target must be an embedded picture")
        data, (w,h), binding = picture_data(base, change)
        ow,oh = shape.image.size
        if not math.isclose(w/h,ow/oh,rel_tol=0.005):
            raise ValueError("replacement has a different aspect ratio; prepare a proportional image or replan the figure box")
        _, rel_id = slide.part.get_or_add_image_part(io.BytesIO(data))
        shape._element.xpath(".//a:blip")[0].set(qn("r:embed"), rel_id)
        record.update(binding)
    else:
        raise ValueError(f"unknown edit {kind}")
    return record


def shape_text(shape):
    """Yield the text a viewer can read on one shape, descending into groups."""
    if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
        for child in shape.shapes:
            yield from shape_text(child)
        return
    if getattr(shape, "has_text_frame", False) and shape.text_frame.text.strip():
        yield shape.text_frame.text.strip()
    if getattr(shape, "has_table", False):
        for row in shape.table.rows:
            for cell in row.cells:
                if cell.text.strip():
                    yield cell.text.strip()


def shown_text(slide):
    """All readable text on a slide; empty means the audience sees nothing to read."""
    return "\n".join(chunk for shape in slide.shapes for chunk in shape_text(shape))


def visual_count(slide):
    """Count pictures, charts and tables, so an object-only page is not called blank."""
    total = 0
    for shape in slide.shapes:
        if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
            total += sum(1 for _ in shape.shapes)
        elif getattr(shape, "has_chart", False) or getattr(shape, "has_table", False):
            total += 1
        elif shape._element.tag in (qn("p:pic"), qn("p:graphicFrame")):
            total += 1
    return total


def estimate_lines(text, pt, width_inches):
    """Approximate wrapped line count for mixed CJK and Latin text."""
    if width_inches <= 0:
        return 0
    em = pt / 72.0
    lines = 0
    for paragraph in text.split("\n"):
        units = sum(em if ord(char) > 0x2E7F else em * 0.55 for char in paragraph)
        lines += max(1, math.ceil(units / width_inches)) if units else 1
    return lines


def overflow(shape):
    """Estimate how much taller the text wants to be than its frame.

    The build used to save decks whose text silently spilled outside the box; this is the
    cheap structural measure that makes the spill visible as a number.
    """
    if not getattr(shape, "has_text_frame", False):
        return None
    text = shape.text_frame.text
    if not text.strip() or not shape.width or not shape.height:
        return None
    sizes = [run.font.size.pt for p in shape.text_frame.paragraphs
             for run in p.runs if run.font.size]
    pt = max(sizes) if sizes else 18.0
    lines = estimate_lines(text, pt, shape.width / 914400 - 0.2)
    needed = lines * pt * 1.22 / 72.0 + 0.05
    box = shape.height / 914400
    return {"object_id": shape.shape_id, "text_length": len(text), "points": round(pt, 1),
            "lines": lines, "needed_inches": round(needed, 2), "box_inches": round(box, 2),
            "ratio": round(needed / box, 2)}
