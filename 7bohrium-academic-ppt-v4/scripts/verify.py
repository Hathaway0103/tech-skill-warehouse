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
    loose = None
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
            if not figure and file.lower().endswith((".csv",".tsv")):
                loose = ("unverifiable", key, hit, "CSV value exists but row, column and unit are unbound. Add cell_refs.")
                continue
            return "match",key,hit,src["locator"]
    if loose:
        return loose
    if unavailable or not searched:
        return "unverifiable",None,None,"missing, changed or unreadable source: "+", ".join(unavailable or refs)
    return "mismatch",None,None,"not located in cited "+("figure/table locators" if figure else "material")+": "+", ".join(searched)


def check_cells(text, spec, refs, sources):
    """Find a labelled measurement in the actual shape, then compare with a unique source row."""
    if not isinstance(spec, dict):
        raise ValueError("each cell_refs entry must be an object")
    key, row_key, row_id = spec["source"], spec["key"], str(spec["row"])
    columns, template, unit = spec["columns"], spec["pattern"], spec["unit"]
    if key not in refs or not isinstance(columns,list) or not columns or not row_id or not unit:
        raise ValueError("cell_refs needs a cited source, row, columns and unit")
    src = sources[key]
    raw = source_text(src["file"],src["sha256"])
    if raw is None:
        raise ValueError("unreadable or changed source: "+key)
    sep = spec.get("delimiter","\t" if src["file"].lower().endswith(".tsv") else ",")
    reader = csv.DictReader(io.StringIO(raw),delimiter=sep)
    headers = reader.fieldnames or []
    if any(headers.count(k)!=1 for k in [row_key,*columns]):
        raise ValueError("missing or ambiguous CSV header")
    rows = [(reader.line_num, data) for data in reader if data.get(row_key)==row_id]
    if len(rows)!=1:
        raise ValueError(f"expected one CSV row for {row_key}={row_id}, found {len(rows)}")
    line, data = rows[0]
    values = [decimal(data[k]) for k in columns]
    if not all(v.is_finite() for v in values):
        raise ValueError("non-finite CSV value")
    if "unit_ref" in spec:
        unit_key_ref = spec["unit_ref"]
        if unit_key_ref not in refs:
            raise ValueError("unit_ref must be cited on this object")
        u = sources[unit_key_ref]
        unit_source = source_text(u["file"],u["sha256"])
        if not unit_source or not re.search(r"(?<![a-zA-Z])"+re.escape(unit)+r"(?![a-zA-Z0-9²^/])",unit_source):
            raise ValueError("unit not located in cited unit_ref")
    targets = {str(i):(c,v) for i,(c,v) in enumerate(zip(columns,values))}
    if "{diff}" in template:
        if len(values)!=2:
            raise ValueError("{diff} requires two source columns")
        targets["diff"] = (" − ".join(columns),values[0]-values[1])
    pattern = re.escape(template)
    for field, value in [("row",row_id),("unit",unit),*((k,None) for k in targets)]:
        tag = "{"+field+"}"
        if template.count(tag)!=1:
            raise ValueError("pattern requires exactly one "+tag)
        pattern = pattern.replace(re.escape(tag), re.escape(value) if value is not None else f"(?P<n{field}>{NUMBER})")
    matches = list(re.finditer(r"(?<![A-Za-z0-9.])"+pattern+r"(?![a-zA-Z0-9²^/])",text))
    context = f"{key} · CSV row {line} · {row_key}={row_id} · {unit}"
    if len(matches)!=1:
        return [], [{"source":key,"value":text,"source_value":template,"state":"mismatch",
                     "detail":f"{context}: expected one labelled passage, found {len(matches)}"}]
    match = matches[0]
    checks, spans = [], []
    for k,(column,value) in targets.items():
        actual = match["n"+k]
        checks.append({"source":key,"value":actual,"source_value":str(value),
                       "state":"match" if decimal(actual)==value else "mismatch",
                       "detail":context+" · "+column})
        spans.append(match.span("n"+k))
    return spans, checks


def verify(folder):
    source_text.cache_clear()
    evidence = json.loads((folder/"evidence.json").read_text("utf-8"))
    deck = Presentation(folder/"presentation.pptx")
    sources, items = evidence["sources"], []
    for page in evidence["pages"]:
        if page.get("skipped"):
            continue
        slide = deck.slides[page["deck_slide"]-1]
        bindings = {}
        for b in page["bindings"]:
            previous = bindings.get(b["object_id"],{})
            binding = {**previous,**b}
            binding["refs"] = list(dict.fromkeys(previous.get("refs",[])+b["refs"]))
            bindings[b["object_id"]] = binding
        for missing in bindings.keys()-{shape.shape_id for shape in slide.shapes}:
            if bindings[missing]["kind"]!="delete":
                items.append({"page":page["page"],"object_id":missing,"kind":"object","value":"absent",
                              "state":"mismatch","detail":"cited object missing from saved slide"})
        for shape in slide.shapes:
            binding = bindings.get(shape.shape_id,{})
            refs = binding.get("refs",page["refs"])
            covered = []
            chunks = list(shape_text(shape))
            cell_specs = binding.get("cell_refs",[])
            if not isinstance(cell_specs,list) or ("cell_refs" in binding and not cell_specs):
                cell_specs = [None]
            for spec in cell_specs:
                try:
                    if len(chunks)!=1 or not shape.has_text_frame:
                        raise ValueError("cell_refs requires a single text shape")
                    spans, checks = check_cells(chunks[0],spec,refs,sources)
                    covered.extend(spans)
                except (InvalidOperation,KeyError,ValueError,TypeError,csv.Error,AttributeError) as error:
                    checks = [{"source":None,"value":str(spec),"source_value":None,
                               "state":"unverifiable","detail":f"cell_refs: {error}"}]
                items.extend({"page":page["page"],"object_id":shape.shape_id,"kind":"cell",
                              "refs":refs,**check} for check in checks)
            for text in chunks:
                for category,pattern in (("quantity",QUANTITY),("reference",FIGURE)):
                    for token in pattern.finditer(text):
                        if category=="quantity" and token.span(1) in covered:
                            continue
                        state,key,hit,reason = compare(token,refs,sources,category=="reference")
                        items.append({"page":page["page"],"object_id":shape.shape_id,"kind":category,
                                      "value":token[0],"refs":refs,"source":key,"source_value":hit,
                                      "state":state,"detail":reason})
            if "columns" in binding:
                raw = source_text(binding["file"],binding["sha256"])
                table = {"page":page["page"],"object_id":shape.shape_id,"kind":"table",
                         "refs":refs,"source":binding["file"]}
                if raw is None or not any(sources[r]["sha256"]==binding["sha256"] for r in refs):
                    items.append({**table,"value":"CSV","state":"unverifiable","detail":"changed or uncited table input"})
                elif not shape.has_table:
                    items.append({**table,"value":"absent","state":"mismatch","detail":"table missing"})
                else:
                    cols = binding["columns"]
                    rows = csv.DictReader(io.StringIO(raw),delimiter=binding.get("delimiter",","))
                    original = {rows.line_num:r for r in rows}
                    indexes = binding["row_numbers"]
                    if len(shape.table.rows)!=len(indexes)+1 or len(shape.table.columns)!=len(cols):
                        items.append({**table,"value":"size","state":"mismatch","detail":"table size changed"})
                    else:
                        for i,n in enumerate([None,*indexes]):
                            for j,c in enumerate(cols):
                                expected = c if n is None else original[n][c]
                                value = shape.table.cell(i,j).text
                                items.append({**table,"value":value,"source_value":expected,
                                              "state":"match" if value==expected else "mismatch",
                                              "detail":f"CSV row {n or 1} · {c}"})
            if "values" in binding and not shape.has_chart:
                items.append({"page":page["page"],"object_id":shape.shape_id,"kind":"chart","value":"absent",
                              "state":"mismatch","detail":"bound native chart missing"})
            if shape.has_chart and "values" in binding:
                if not any(sources[r]["sha256"]==binding["sha256"] for r in refs):
                    items.append({"page":page["page"],"object_id":shape.shape_id,"kind":"chart","value":"CSV",
                                  "state":"unverifiable","detail":"chart input not among cited materials"})
                if binding.get("unit"):
                    axis = shape.chart.value_axis
                    caption = axis.axis_title.text_frame.text if axis.has_title else ""
                    if caption != binding["unit"]:
                        items.append({"page":page["page"],"object_id":shape.shape_id,"kind":"chart","value":caption,
                                      "state":"mismatch","detail":"axis title differs from "+binding["unit"]})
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
                        state = "unverifiable" if expected is None else (
                            "match" if value is not None and decimal(value)==decimal(expected) else "mismatch")
                        items.append({"page":page["page"],"object_id":shape.shape_id,"kind":"chart",
                                      "value":value,"source_value":expected,"source":binding["file"],"refs":refs,
                                      "state":state,"detail":f"{rows[row][0]} · {key} · CSV row {binding['plotted_rows'][row]}"})
    result = {"deck_sha256":hashlib.sha256((folder/"presentation.pptx").read_bytes()).hexdigest(), "counts":{s:sum(i["state"]==s for i in items) for s in ("match","mismatch","unverifiable")},"items":items}
    (folder/"verify.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    return result


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder",type=Path,required=True)
    counts = verify(parser.parse_args().folder)["counts"]
    print(json.dumps(counts))
    raise SystemExit(2 if counts["mismatch"] or counts["unverifiable"] else 0)
