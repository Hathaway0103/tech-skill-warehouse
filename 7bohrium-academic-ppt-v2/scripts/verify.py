"""Compare slide quantities and figure references with their cited local material."""
import argparse
import csv
from decimal import Decimal, InvalidOperation
from functools import lru_cache
import hashlib
import io
import json
from pathlib import Path
import re
import shutil
import subprocess

from pptx import Presentation
from objects import shape_text


NUMBER = r"[-+−]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?"
UNIT = r"m/s(?:²|\^2|2)|r/min|rpm|kHz|Hz|°C|MPa|kPa|Pa|mm|cm|[μµ]m|nm|kg|mg|g|mL|[μµ]L|L|min|ms|s|kV|V|mA|A|W|eV|mol|mM|[μµ]M|K|%"
QUANTITY = re.compile(r"(?<![.\dA-Za-z])("+NUMBER+r")\s*("+UNIT+r")(?![A-Za-z0-9²^/])")
FIGURE = re.compile(r"(图|表|\bFig(?:ure)?\.?|\bTable)\s*(\d+)([a-z]?)",re.I)


def decimal(value):
    return Decimal(str(value).replace("−","-"))


def unit_key(unit):
    return unit.replace("µ","μ").replace("m/s2","m/s²").replace("m/s^2","m/s²").replace("rpm","r/min")


def label(match):
    word,num,panel = match.groups()
    return ("table" if word.lower() in {"表","table"} else "figure",num,panel.lower())


@lru_cache(maxsize=128)
def source_text(file, digest):
    path = Path(file)
    try:
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=digest:
            return None
        if path.suffix.lower()==".pdf":
            try:
                import pymupdf
            except ImportError:
                tool = shutil.which("pdftotext")
                if not tool:
                    return None
                proc = subprocess.run([tool,"-enc","UTF-8",file,"-"],capture_output=True,timeout=40)
                return proc.stdout.decode("utf-8") if proc.returncode==0 and proc.stdout.strip() else None
            with pymupdf.open(stream=raw,filetype="pdf") as doc:
                text = "\n".join(p.get_text() for p in doc)
                return text if text.strip() else None
        if path.suffix.lower() in {".csv",".tsv",".txt",".md"}:
            return raw.decode("utf-8-sig")
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired):
        pass
    return None


def compare(token, refs, sources, figure=False):
    unavailable, searched = [], []
    for key in refs:
        src = sources[key]
        file = src["file"]
        text = source_text(file,src["sha256"])
        if text is None:
            unavailable.append(key)
            continue
        searched.append(key)
        if figure:
            candidates = FIGURE.finditer(src["locator"])
            hit = next((m[0] for m in candidates if label(m)==label(token)), None)
        elif Path(file).suffix.lower() in {".csv",".tsv"}:
            # A CSV without units supports the numerical value only. Do not infer units.
            hit = None
            for row in csv.reader(io.StringIO(text),delimiter="\t" if file.lower().endswith(".tsv") else ","):
                for cell in row:
                    try:
                        same = decimal(cell)==decimal(token[1])
                    except InvalidOperation:
                        continue
                    if same:
                        hit = cell
                        break
                if hit is not None:
                    break
        else:
            hit = next((m[0] for m in QUANTITY.finditer(text) if decimal(m[1])==decimal(token[1])
                        and unit_key(m[2])==unit_key(token[2])),None)
        if hit is not None:
            return "match",key,hit,("CSV numeric occurrence; check unit and context" if file.lower().endswith((".csv",".tsv")) and not figure else src["locator"])
    if unavailable or not searched:
        return "unverifiable",None,None,"missing, changed or unreadable source: "+", ".join(unavailable or refs)
    return "mismatch",None,None,"not located in cited "+("figure/table locators" if figure else "material")+": "+", ".join(searched)


def verify(folder):
    evidence = json.loads((folder/"evidence.json").read_text("utf-8"))
    deck = Presentation(folder/"deck.pptx")
    sources, items = evidence["sources"], []
    for page in evidence["pages"]:
        if page.get("skipped"):
            continue
        slide = deck.slides[page["deck_slide"]-1]
        bindings = {b["object_id"]:b for b in page["bindings"]}
        for shape in slide.shapes:
            binding = bindings.get(shape.shape_id,{})
            refs = binding.get("refs",page["refs"])
            for text in shape_text(shape):
                for category,pattern in (("quantity",QUANTITY),("reference",FIGURE)):
                    for token in pattern.finditer(text):
                        state,key,hit,reason = compare(token,refs,sources,category=="reference")
                        items.append({"page":page["page"],"object_id":shape.shape_id,"kind":category,
                                      "value":token[0],"refs":refs,"source":key,"source_value":hit,
                                      "state":state,"detail":reason})
            if shape.has_chart and "values" in binding:
                rows = binding["values"]
                data = source_text(binding["file"],binding["sha256"])
                checked = []
                if data is not None:
                    records = csv.DictReader(io.StringIO(data),delimiter=binding.get("delimiter",","))
                    by_line = {records.line_num:row for row in records}
                    checked = [by_line.get(n,{}) for n in binding["plotted_rows"]]
                series_list = list(shape.chart.series)
                categories = [c.label for c in shape.chart.plots[0].categories]
                if ([s.name for s in series_list]!=binding["series"]
                        or categories!=[str(row[0]) for row in rows]
                        or any(len(s.values)!=len(rows) for s in series_list)):
                    items.append({"page":page["page"],"object_id":shape.shape_id,"kind":"chart",
                                  "value":"series/categories","refs":refs,"source":binding["file"],
                                  "source_value":binding["series"],"state":"mismatch",
                                  "detail":"chart categories, series names or point count differ from binding"})
                    continue
                for col,series in enumerate(series_list,1):
                    for row,value in enumerate(series.values):
                        key = binding["series"][col-1]
                        expected = checked[row].get(key) if row<len(checked) else None
                        state = "unverifiable" if expected is None else ("match" if decimal(value)==decimal(expected) else "mismatch")
                        items.append({"page":page["page"],"object_id":shape.shape_id,"kind":"chart",
                                      "value":value,"source_value":expected,"source":binding["file"],"refs":refs,
                                      "state":state,"detail":f"{rows[row][0]} · {key} · CSV row {binding['plotted_rows'][row]}"})
    result = {"counts":{s:sum(i["state"]==s for i in items) for s in ("match","mismatch","unverifiable")},"items":items}
    (folder/"verify.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    return result


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder",type=Path,required=True)
    counts = verify(parser.parse_args().folder)["counts"]
    print(json.dumps(counts))
    raise SystemExit(2 if counts["mismatch"] or counts["unverifiable"] else 0)
