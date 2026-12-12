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


def exercise(work):
    check_contracts(work)
    shutil.copytree(ROOT/"assets", work/"assets")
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
          "three encoding channels, source update, invalid data, transport and reaction roles.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pathway-test-") as folder:
        exercise(Path(folder))
