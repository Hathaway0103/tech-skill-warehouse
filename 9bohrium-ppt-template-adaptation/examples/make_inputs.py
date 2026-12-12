"""Create synthetic source files for the interface example. All values are illustrative."""
import argparse
import io
import json
from pathlib import Path
from zipfile import ZipFile

from lxml import etree
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.util import Inches


def main(folder):
    folder.mkdir(parents=True, exist_ok=False)
    target = Presentation()
    target.slide_width = Inches(13.3333)
    layout = target.slide_layouts[1]
    layout.name = "Seminar | Evidence"
    for index in (0, 1):
        slot = layout.placeholders.get(idx=index)
        slot.left, slot.width = Inches(.8), Inches(11.7)
        slot.top, slot.height = (Inches(.3), Inches(1.15)) if index == 0 else (Inches(1.65), Inches(5.35))
    for index in (0, 1):
        slot = target.slide_layouts[0].placeholders.get(idx=index)
        original_top, original_height = slot.top, slot.height
        slot.left, slot.width = Inches(.8), Inches(11.7)
        slot.top, slot.height = original_top, original_height
    target.slides.add_slide(layout).shapes.title.text = "Template sample"
    stream = io.BytesIO()
    target.save(stream)
    with ZipFile(stream) as original, ZipFile(folder/"target.pptx", "w") as output:
        for member in original.infolist():
            data = original.read(member)
            if member.filename == "ppt/theme/theme1.xml":
                root = etree.fromstring(data)
                accent = root.find(".//{*}clrScheme/{*}accent1/{*}srgbClr")
                accent.set("val", "087E82")
                data = etree.tostring(root, encoding="utf-8", xml_declaration=True, standalone=True)
            output.writestr(member, data)
    deck = Presentation()
    start = deck.slides.add_slide(deck.slide_layouts[0])
    start.shapes.title.text = "Probe calibration"
    start.placeholders[1].text = "Bench memo | illustrative data"
    result = deck.slides.add_slide(deck.slide_layouts[5])
    result.shapes.title.text = "Fig. 1   Mean absolute error fell"
    d = CategoryChartData()
    d.categories = ["Before", "After"]
    d.add_series("Mean absolute error (K)", [.8, .3])
    graph = result.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1), Inches(1.8),
                                    Inches(8), Inches(4.5), d)
    graph.chart.value_axis.has_title = True
    graph.chart.value_axis.axis_title.text_frame.text = "Mean absolute error (K)"
    graph.chart.plots[0].has_data_labels = True
    graph.chart.plots[0].data_labels.show_value = True
    graph.chart.plots[0].vary_by_categories = False
    end = deck.slides.add_slide(deck.slide_layouts[1])
    end.shapes.title.text = "Repeat at other setpoints"
    end.placeholders[1].text = "Tested at 20 °C only.\nMeasurements came from one probe."
    deck.save(folder/"source.pptx")
    (folder/"memo.txt").write_text("Synthetic memo, for interface testing only.\n"
        "§1 Question: does calibration reduce the probe's mean absolute error at 20 °C?\n"
        "§2 Method and Fig. 1: same probe and setpoint; before 0.8 K, after 0.3 K.\n"
        "§3 Scope: one probe at one setpoint; other conditions were not tested.\n", encoding="utf8")
    def mapped(page, shape, slot):
        return {"kind":"copy", "slot":slot, "from":[page,shape.shape_id]}
    pages = [
        {"role":"opening", "claim":"Calibration check at 20 °C", "refs":["question"], "layout":0,
         "notes":"Ask whether calibration reduces mean absolute error at the tested setpoint.",
         "objects":[mapped(1, start.shapes.title, 0), mapped(1,start.placeholders[1],1)]},
        {"role":"result", "claim":"Observed mean absolute error fell from 0.8 K to 0.3 K.",
         "refs":["measurement"], "layout":1,
         "notes":"Figure 1 compares the same probe and setpoint. Read the axis in kelvin.",
         "objects":[mapped(2,result.shapes.title,0), mapped(2,graph,1)]},
        {"role":"limitation", "claim":"Evidence covers a single setpoint and probe.", "refs":["limits"],
         "layout":1, "notes":"Close by naming the conditions needed to check generalization.",
         "uncertainty":["Other setpoints and probes were not studied."],
         "objects":[mapped(3,end.shapes.title,0), mapped(3,end.placeholders[1],1)]}]
    plan = {"case_id":"example-calibration", "starting_deck":"source.pptx", "template":"target.pptx",
            "slide_count":3, "sources":{k:{"file":"memo.txt","locator":v} for k,v in
            [("question","§1"),("measurement","§2, Fig. 1"),("limits","§3")]}, "pages": pages}
    (folder/"plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    main(parser.parse_args().folder)
