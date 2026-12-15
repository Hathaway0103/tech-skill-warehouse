"""Source-backed error intervals and comparisons for existing chart series."""
import csv


def error_columns(error):
    if not error:
        return ()
    if not str(error.get("meaning","")).strip():
        raise ValueError("error bars need a reported meaning, e.g. SD or 95% CI")
    fields = {"delta":("minus","plus"),"bounds":("low","high")}.get(error["mode"])
    if fields is None:
        raise ValueError("error mode must be delta or bounds")
    return tuple(error[k] for k in fields)


def interval(error, row, line, estimate, missing, number):
    cols = error_columns(error)
    raw = [row[col].strip() for col in cols]
    result = {"meaning":error["meaning"],"mode":error["mode"],"columns":cols,"raw":raw,"csv_line":line}
    if estimate is None or any(v in missing for v in raw):
        return dict(result, bounds=None)
    lo, hi = map(number, raw)
    if error["mode"] == "delta":
        if min(lo,hi)<0:
            raise ValueError(f"line {line}: negative error magnitude")
        lo,hi = estimate-lo,estimate+hi
    if not lo<=estimate<=hi:
        raise ValueError(f"line {line}: error interval excludes estimate")
    return dict(result,bounds=[number(lo),number(hi)])


def comparison_text(item, sources, directory):
    if not item.get("refs") or any(key not in sources for key in item["refs"]):
        raise ValueError(f"{item['id']}: comparison needs source references")
    if "cell" not in item:
        if not str(item.get("label","")).strip():
            raise ValueError(f"{item['id']}: supply reported label or source cell")
        return str(item["label"]), {"refs":item["refs"]}
    cell = item["cell"]
    key = cell["source"]
    if key not in item["refs"] or not cell["where"]:
        raise ValueError(f"{item['id']}: cite the comparison table and select a unique row")
    path = directory / sources[key]["file"]
    from figure_io import digest
    with path.open(encoding=cell.get("encoding","utf-8-sig"), newline="") as stream:
        reader = csv.DictReader(stream,delimiter=cell.get("delimiter","\t" if path.suffix.lower()==".tsv" else ","))
        names = reader.fieldnames or []
        if not {cell["column"],*cell["where"]} <= set(names) or len(names)!=len(set(names)):
            raise ValueError(f"{item['id']}: comparison columns absent or ambiguous")
        hits = []
        for row in reader:
            if None in row or None in row.values():
                raise ValueError(f"{path.name}:{reader.line_num}: wrong column count")
            if all(row[k].strip()==str(v) for k,v in cell["where"].items()):
                hits.append((reader.line_num,row[cell["column"]].strip()))
    if len(hits)!=1 or not hits[0][1]:
        raise ValueError(f"{item['id']}: comparison label needs exactly one nonempty source cell")
    line,label = hits[0]
    return label, {**cell,"file":str(sources[key]["file"]),"sha256":digest(path),"csv_line":line}


def draw_comparisons(figure, group, chart, marks, directory, y0, svg, text):
    records = []
    for i,item in enumerate(chart.get("comparisons",[])):
        endpoints = []
        for field in ("left","right"):
            ref = item[field]
            key = ref["series"],ref["x"]
            choices = marks.get(key,[])
            if len(choices)!=1:
                raise ValueError(f"{item['id']}: {key} must identify one plotted point (use strings for category x and numbers for numeric x)")
            endpoints.append(choices[0])
        a,b = endpoints
        if a["x_draw"]==b["x_draw"]:
            raise ValueError(f"{item['id']}: endpoints coincide; use grouped bars or place a manual annotation")
        label,source = comparison_text(item,figure.sources,directory)
        g = figure.group(group,dict(item,label=label))
        left,right=sorted([a["x_draw"],b["x_draw"]])
        y = y0+18+25*i
        svg(g,"path",d=f"M{left},{y+5} V{y} H{right} V{y+5}",fill="none",stroke="#25394D",
            data_role="comparison",stroke_width=1.5)
        text(g,label,(left+right)/2,y-4,size=13,anchor="middle")
        records.append(dict(id=item["id"],label=label,source=source,refs=item["refs"],left=a,right=b))
    return records
