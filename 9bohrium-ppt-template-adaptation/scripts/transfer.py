"""Move data-bearing objects into target layout slots, retaining editable content."""
import io
from copy import deepcopy

from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.oxml.ns import qn
from pptx.parts.chart import ChartPart
from pptx.parts.embeddedpackage import EmbeddedXlsxPart

from objects import sha, slot_or_box


def chart_into(slide, source, box):
    old = source.chart.part
    workbook = old.chart_workbook.xlsx_part
    if workbook is None or len(old.rels) != 1 or workbook.content_type != EmbeddedXlsxPart.content_type:
        raise ValueError("chart needs a self-contained XLSX; rebuild from verified source data")
    package = slide.part.package
    part = ChartPart.load(package.next_partname(ChartPart.partname_template),
                          old.content_type, package, old.blob)
    part.chart_workbook.xlsx_part = EmbeddedXlsxPart.new(workbook.blob, package)
    rid = slide.part.relate_to(part, RT.CHART)
    tree = slide.shapes
    shape = tree._shape_factory(tree._add_chart_graphicFrame(rid, *box))
    return shape, {"workbook_sha256": sha(workbook.blob)}


def table_into(slide, source, box):
    table = source.table
    clone = deepcopy(table._tbl)
    if any(k.startswith("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}")
           for node in clone.iter() for k in node.attrib):
        raise ValueError("table contains linked content; rebuild its cells and links explicitly")
    shape = slide.shapes.add_table(len(table.rows), len(table.columns), *box)
    original = shape.table._tbl
    original.getparent().replace(original, clone)
    for elems, attr, total in [(clone.tblGrid.gridCol_lst, "w", box[2]), (clone.tr_lst, "h", box[3])]:
        lengths = [int(e.get(attr)) for e in elems]
        available = sum(lengths)
        for element, length in zip(elems, lengths):
            element.set(attr, str(round(total * length / available)))
    return shape, {}


def copy_text(frame, source):
    # Keep run boundaries, scientific baseline shifts and semantic emphasis.
    # Inherit the destination's typeface/size, paragraph spacing and color.
    body = source.text_frame._txBody
    unsafe = body.xpath(".//a:hlinkClick | .//a:hlinkMouseOver | .//a:fld")
    if unsafe or any(node.tag.endswith("}oMath") for node in body.iter()):
        raise ValueError("linked, field, or math text requires an explicitly reconstructed object")
    frame.clear()
    frame.word_wrap = True
    for i, old in enumerate(body.p_lst):
        dest = frame.add_paragraph() if i else frame.paragraphs[0]
        dest.level = source.text_frame.paragraphs[i].level
        for element in old:
            if element.tag == qn("a:br"):
                dest.add_line_break()
            elif element.tag == qn("a:r"):
                run = dest.add_run()
                run.text = element.text
                if element.rPr is not None:
                    for key in ("b", "i", "u", "strike", "baseline", "lang"):
                        value = element.rPr.get(key)
                        if value is not None:
                            run._r.get_or_add_rPr().set(key, value)


def copy_shape(slide, item, source, size):
    target, box = slot_or_box(slide, item, size)
    if source.rotation:
        raise ValueError("rotated source shape requires explicit re-layout")
    detail = {}
    if source.has_chart:
        shape, detail = chart_into(slide, source, box)
    elif source.has_table:
        shape, detail = table_into(slide, source, box)
    elif source._element.tag == qn("p:pic"):
        if source._element.xpath(".//a:extLst") or not source._element.xpath(".//a:blip[@r:embed]"):
            raise ValueError("linked/extended picture requires a checked source image")
        image = source.image
        left, top, right, bottom = (source.crop_left, source.crop_top, source.crop_right, source.crop_bottom)
        w, h = image.size
        visible_w, visible_h = w*(1-left-right), h*(1-top-bottom)
        if min(visible_w, visible_h) <= 0:
            raise ValueError("invalid picture crop")
        scale = min(box[2]/visible_w, box[3]/visible_h)
        width, height = round(visible_w*scale), round(visible_h*scale)
        shape = slide.shapes.add_picture(io.BytesIO(image.blob), box[0]+(box[2]-width)//2,
                                         box[1]+(box[3]-height)//2, width, height)
        shape.crop_left, shape.crop_top, shape.crop_right, shape.crop_bottom = left, top, right, bottom
        detail["image_sha256"] = sha(image.blob)
    elif source.has_text_frame and source.text.strip() and (
            source.is_placeholder or source.shape_type == MSO_SHAPE_TYPE.TEXT_BOX):
        shape = target if target is not None else slide.shapes.add_textbox(*box)
        copy_text(shape.text_frame, source)
    else:
        raise ValueError("unsupported source object; reconstruct it explicitly and record its source ID")
    if target is not None and target is not shape:
        shape._element._nvXxPr.cNvPr.id = target.shape_id
        target._replace_placeholder_with(shape._element)
    if "name" in item:
        shape.name = item["name"]
    return {"object_id": shape.shape_id, "kind": "copy", **detail}
