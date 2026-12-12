"""Run the packaged example and regression checks in a fresh temporary directory."""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def require(test, message):
    if not test:
        raise RuntimeError(message)


def run(work, *args, error=None):
    result = subprocess.run([sys.executable, str(ROOT/"scripts"/"figure.py"), *args], cwd=work,
                            capture_output=True, encoding="utf-8",
                            env={**os.environ, "PYTHONUTF8":"1", "PYTHONDONTWRITEBYTECODE":"1"})
    if error is None:
        require(result.returncode == 0, result.stderr)
    else:
        require("Traceback" not in result.stderr, result.stderr)
        require(result.returncode != 0 and error in result.stderr, f"expected {error}: {result.stderr}")


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def check_contracts(work):
    def check(contract, fields, error=None):
        save(work/"case.json", {"case_id": "demo", "output_contract": contract})
        save(work/"result.json", {"case_id": "demo", **fields})
        run(work, "check-result", "case.json", "result.json", error=error)

    fields = {"properties": ["svg", "pdf", {"name": "notes", "required": False}]}
    check(fields, {"svg": "p.svg", "pdf": "p.pdf"})
    check({"schema": fields}, {"svg": "p.svg"}, "$.pdf: missing")
    schema = {"$schema": "http://json-schema.org/draft-07/schema#",
              "properties": {"svg": {"$ref": "#/definitions/name"}}, "required": ["svg"],
              "definitions": {"name": {"type": "string", "minLength": 1}}}
    if importlib.util.find_spec("jsonschema") is None:
        check(schema, {"svg":"p.svg"}, "install jsonschema")
        print("JSON Schema dependency absent; field-list checks passed")
        return
    check(schema, {"svg":"p.svg"})
    check(schema, {"svg":42}, "$.svg")
    check({**schema, "properties":["svg"]}, {}, "invalid JSON Schema")
    check({"$ref":"#/definitions/absent"}, {}, "unresolved JSON Schema reference")


def check_new_workflows(work):
    """Exercise the CLI with a fork, a feedback loop, asymmetric bounds, and a nested edit."""
    chart_table = work/"data.csv"
    chart_table.write_text("time,arm,mean,lo,hi,comparison\n"
                           "5,A,4,2,7,\n5,B,5,4,7,\n15,A,8,6,11,\n15,B,12,9,17,p = 0.032\n")
    sources = {"table":{"file":"data.csv","locator":"records 1–4, synthetic"}}
    paired = {"id":"c15","left":{"series":"A","x":"15"},"right":{"series":"B","x":"15"},
              "cell":{"source":"table","where":{"time":"15","arm":"B"},"column":"comparison"},"refs":["table"]}
    chart = {"id":"signal","kind":"bar","x_kind":"category","x":80,"y":60,"w":380,"h":185,
             "file":"data.csv","x_column":"time","x_label":"Time","y_label":"Signal","group_column":"arm",
             "series":[{"id":key,"group":key,"label":key,"column":"mean","error":{
                 "meaning":"95% CI","mode":"bounds","low":"lo","high":"hi"}} for key in ("A","B")],
             "comparisons":[paired],"refs":["table"]}
    def chart_run(error=None):
        save(work/"chart.json",{"charts":[chart],"sources":sources})
        run(work,"build","chart.json","chart.svg","--record","chart.ev.json",error=error)
    chart_run()
    ev = json.loads((work/"chart.ev.json").read_text(encoding="utf-8"))["data_mapping"][0]
    record = ev["comparisons"][0]
    require([record[k]["csv_line"] for k in ("left","right","source")]==[4,5,5], "comparison rows")
    root = ET.parse(work/"chart.svg")
    ns = "{http://www.w3.org/2000/svg}"
    require(record["label"]=="p = 0.032" and len(root.findall(".//*[@data-role='error-bar']"))==4,
            "chart interval or comparison absent")
    bracket = root.find(".//*[@data-role='comparison']").get("d")
    import re
    coords = list(map(float,re.findall(r"-?[0-9.]+",bracket)))
    for endpoint, x_draw in zip(("left","right"),(coords[0],coords[3])):
        bar=root.find(f".//*[@id='{record[endpoint]['svg_id']}']/{ns}rect")
        require(abs(float(bar.get("x"))+float(bar.get("width"))/2-x_draw)<0.001, "bracket misses bar")
    require(ev["series"][1]["rows"][-1]["error"]["bounds"]==[9,17] and ev["y_domain"][1]>=17,
            "asymmetric interval was altered or clipped")
    chart_table.write_text(chart_table.read_text().replace("12,9,17,p = 0.032","12,8,18,ns"))
    chart_run()
    updated=json.loads((work/"chart.ev.json").read_text())["data_mapping"][0]
    require(updated["series"][1]["rows"][-1]["error"]["bounds"]==[8,18]
            and updated["comparisons"][0]["label"]=="ns", "stale source mapping")
    paired["cell"]["where"]={"arm":"B"}
    chart_run("exactly one")
    paired["cell"]["where"]={"time":"15","arm":"B"}
    chart["y_domain"]=[0,15]
    chart_run("cover source values")
    del chart["y_domain"]
    for series in chart["series"]:
        series["error"]={"meaning":"SEM","mode":"delta","minus":"lo","plus":"lo"}
    chart_run()
    delta=json.loads((work/"chart.ev.json").read_text())["data_mapping"][0]
    require(delta["series"][0]["rows"][0]["error"]["bounds"]==[2,6], "symmetric error amplitude")

    original=json.loads((work/"assets/example.json").read_text(encoding="utf-8"))
    auto={key:original[key] for key in ("sources","nodes","regions","edges")}
    auto["layout"]="auto"
    auto["edges"].append({"id":"branch","from":"R","to":"B","relation":"activate","refs":["s3"]})
    for item in [*auto["regions"],*auto["nodes"],*auto["edges"]]:
        for key in ("x","y","w","h","via","start","end","label_at"):
            item.pop(key,None)
    save(work/"assets/auto.json",auto)
    def auto_run():
        run(work,"pathway","assets/auto.json","auto.svg","--record","layout.json")
        return (work/"auto.svg").read_bytes()
    require(auto_run()==auto_run(), "nondeterministic auto-layout")
    layout=json.loads((work/"layout.json").read_text(encoding="utf-8"))["layout"]
    require(layout["edges"]["eBR"]["feedback"], "missing feedback route")
    require(layout["edges"]["branch"]["points"][-1]!=layout["edges"]["eAB"]["points"][-1],
            "binding and activation share an endpoint")
    from layout import clear, overlap
    from itertools import combinations
    for a,b in combinations(layout["nodes"].values(),2):
        require(not overlap(a["bounds"],b["bounds"]), "overlapping auto nodes")
    for edge in auto["edges"]:
        obstacles=[n["bounds"] for key,n in layout["nodes"].items() if key not in (edge["from"],edge["to"])]
        pts=layout["edges"][edge["id"]]["points"]
        require(all(clear(p,q,obstacles) for p,q in zip(pts,pts[1:])), "routed through an unrelated node")

    source=work/"native.svg"
    source.write_text('<svg xmlns="http://www.w3.org/2000/svg"><defs><clipPath id="clip"><rect width="50" height="20"/>'
                      '</clipPath></defs><g clip-path="url(#clip)"><text><tspan>Condition </tspan>'
                      '<tspan id="term">Dark</tspan></text></g></svg>')
    import hashlib
    patch={"source_sha256":hashlib.sha256(source.read_bytes()).hexdigest(),"sources":sources,
           "operations":[{"op":"set_text","id":"term","expect_before":"Dark","value":"Shaded","refs":["table"]}]}
    def edit(error=None):
        save(work/"edit.json",patch)
        run(work,"edit","native.svg","edit.json","native-new.svg","--record","edit.ev.json",error=error)
    edit()
    edited=ET.parse(work/"native-new.svg").getroot()
    leaf=edited.find(".//*[@id='term']")
    require(leaf.text=="Shaded","native edit")
    leaf.text="Dark"
    require(ET.tostring(edited)==ET.tostring(ET.parse(source).getroot()),"native source collateral changes")
    patch["operations"][0]["expect_before"]="other"
    edit("expect_before")
    patch["source_sha256"]="0"*64
    edit("source_sha256")


def exercise(work):
    check_contracts(work)
    shutil.copytree(ROOT/"assets", work/"assets")
    check_new_workflows(work)
    def draw(error=None):
        run(work, "pathway", "assets/example.json", "p.svg", "--record", "ev.json", error=error)
    draw()
    run(work, "inspect", "p.svg")
    run(work, "edit", "p.svg", "assets/example-edit.json", "edited.svg", "--record", "changes.json")
    first, second = [ET.parse(work/f).getroot() for f in ("p.svg","edited.svg")]
    changed = next(el for el in second.iter() if el.text == "Protein A1")
    changed.text = "Protein A"
    require(ET.tostring(first) == ET.tostring(second), "unrelated SVG objects changed")
    run(work, "export", "edited.svg", "edited", "--dpi", "300", "--require-embedded-fonts")
    report = json.loads((work/"edited.export.json").read_text(encoding="utf-8"))
    png = report["outputs"]["png"]
    require(report["cjk"]["expected"] >= 8 and all(abs(d-300) < 0.1 for d in png["dpi"]), "CJK/DPI")
    require(abs(png["width_px"] - 200*300/25.4) < 1.1, "pixel width")
    require(all(f["embedded"] for f in report["outputs"]["pdf"]["fonts"]), "font embedding")
    case = {"case_id":"demo","output_contract":{"required":["case_id"]}}
    save(work/"case.json", case)
    save(work/"result.json", {"case_id":"demo"})
    def verify(error=None):
        run(work,"check-result","case.json","result.json","--svg","p.svg","--evidence","ev.json",error=error)
    verify()
    node = first.find(".//*[@id='A']")
    sample = first.find(".//*[@id='abundance-bin-1']")
    for group, role in ((node, "body"), (sample, "swatch")):
        shape = group.find(f"./*[@data-role='{role}']")
        group.insert(0, ET.Element(shape.tag, {"fill": "#FFFFFF", "data-role": "decoration"}))
    ET.ElementTree(first).write(work/"p.svg", encoding="utf-8")
    verify()
    # Untagged 1.1 files must still resolve an unambiguous shape after metadata.
    for group, role in ((node, "body"), (sample, "swatch")):
        group.remove(group[0])
        del group.find(f"./*[@data-role='{role}']").attrib["data-role"]
        group.insert(0, ET.Element("{http://www.w3.org/2000/svg}desc"))
    ET.ElementTree(first).write(work/"p.svg", encoding="utf-8")
    verify()
    node.find("{http://www.w3.org/2000/svg}rect").set("fill","#123456")
    ET.ElementTree(first).write(work/"p.svg", encoding="utf-8")
    verify("SVG visual property differs")
    table = work/"assets/example-levels.csv"
    table.write_text("entity,signal\nA,3\nB,1\n")
    draw()
    require(ET.parse(work/"p.svg").find(".//*[@id='A']")[0].get("fill") == "#92C8CB","table update")
    table.write_text("entity,signal\nA,3\nA,2\n")
    draw("ambiguous key")
    table.write_text("entity,signal\nA,3\nB,1\n")
    path = work/"assets/example.json"
    spec = json.loads(path.read_text(encoding="utf-8"))
    rule = spec["encodings"][0]
    for channel in ("edge_width","node_size"):
        rule.update(channel=channel,base_size=20)
        for b, style in zip(rule["bins"], [1,2]):
            b["style"] = style
        if channel == "edge_width":
            rule["targets"] = ["eRA","eBR"]
            table.write_text("entity,signal\neRA,1\neBR,3\n")
        else:
            rule["targets"] = ["A","B"]
            table.write_text("entity,signal\nA,3\nB,1\n")
        save(path,spec)
        draw()
        verify()
    spec.pop("encodings")
    for n, name in zip(spec["nodes"][:3], ("microRNA", "lncRNA", "novel-X")):
        n["entity_type"] = name
    save(path, spec)
    draw()
    audit = json.loads((work/"ev.json").read_text(encoding="utf-8"))
    entities = audit["entities"]
    require(entities["L"]["normalized_type"] == "mirna" and entities["R"]["normalized_type"] == "lncrna", "RNA alias")
    require(entities["A"]["normalized_type"] is None and any(
        "A:" in msg and "novel-X" in msg and "modification-target" in msg for msg in audit["warnings"]
    ), "unknown type warning")
    for relation, mark in [("modify","M"),("phosphorylate","P"),("ubiquitinate","Ub"),("recruit","R")]:
        spec["edges"][2]["relation"] = relation
        save(path,spec)
        draw()
        group = ET.parse(work/"p.svg").find(".//*[@id='eAB']")
        require(any(e.text == mark for e in group), f"missing {mark} endpoint")
    edge = spec["edges"][2]
    edge["relation"] = "transport"
    for node in spec["nodes"][-2:]:
        node["canonical_id"] = node["id"]
    save(path,spec)
    draw("transport canonical_id conflicts")
    edge["relation"] = "substrate"
    save(path,spec)
    draw("lacks a process node")
    spec["nodes"][-1]["entity_type"] = "process"
    save(path,spec)
    draw()
    spec["nodes"][-1]["allowed_regions"] = ["outside"]
    save(path,spec)
    draw("allowed_regions")
    print(f"PASS: edit fidelity, CJK PDF and raster, embedded fonts, {png['width_px']} px, "
          "auto-routing, interval/bracket data binding, original SVG edit, encoding and semantic checks.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pathway-test-") as folder:
        exercise(Path(folder))
