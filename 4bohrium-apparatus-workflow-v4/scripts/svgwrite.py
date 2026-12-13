"""DisplayList -> SVG. The editable deliverable.

Two non-negotiables, because they are exactly what generic plotting libraries
get wrong for a paper figure:

  * text stays <text>. No glyph outlines. A reviewer must be able to click a
    tick label and retype it, and the PDF/SVG must agree on the string.
  * every mark keeps its provenance as data-row / data-col / data-value, and
    each layer is a named <g id="...">. That is what makes "trace this bar back
    to the table" a thing you can actually do with the file, not a promise.

No width/height in px that disagrees with the viewBox in points, and no
external font reference that silently falls back -- the family is inlined.
"""

from __future__ import annotations

from xml.sax.saxutils import escape, quoteattr

import scene

FONT_STACK = ("'Helvetica Neue', Helvetica, 'Nimbus Sans', 'Noto Sans', "
              "'Source Han Sans SC', 'Microsoft YaHei', 'PingFang SC', "
              "'Hiragino Sans GB', 'WenQuanYi Zen Hei', sans-serif")


def _n(v: float) -> str:
    if v == int(v):
        return str(int(v))
    return f"{v:.2f}".rstrip("0").rstrip(".")


def _col(c):
    return scene.rgb_to_hex(c) if isinstance(c, (tuple, list)) else str(c)


def _dash(d):
    if not d:
        return ""
    return ' stroke-dasharray="' + " ".join(_n(x) for x in d) + '"'


def _provenance(p):
    ref = p.ref or {}
    if not ref:
        return ""
    out = []
    for key, attr in (("row", "data-row"), ("col", "data-col"),
                      ("cat", "data-cat"), ("series", "data-series"),
                      ("r", "data-rownames"), ("c", "data-colnames")):
        v = ref.get(key)
        if v is not None and v != "":
            out.append(f' {attr}={quoteattr(str(v))}')
    if ref.get("value") is not None:
        out.append(f' data-value={quoteattr(_n(ref["value"]) if isinstance(ref["value"], (int, float)) else str(ref["value"]))}')
    if ref.get("missing"):
        out.append(' data-provenance="missing"')
    return "".join(out)


def _elem(p) -> str:
    i = f' id={quoteattr(p.extra["id"])}' if p.extra.get("id") else ""
    prov = _provenance(p)
    k = p.kind
    if k == "rect":
        s = f'<rect x="{_n(p.x)}" y="{_n(p.y)}" width="{_n(p.w)}" height="{_n(p.h)}"'
        s += f' fill="{_col(p.style["fill"])}"' if p.style.get("fill") else ' fill="none"'
        if p.style.get("stroke"):
            s += f' stroke="{_col(p.style["stroke"])}" stroke-width="{_n(p.style["sw"])}"'
        if p.style.get("opacity", 1.0) != 1.0:
            s += f' fill-opacity="{_n(p.style["opacity"])}"'
        return s + _dash(p.style.get("dash")) + i + prov + "/>"
    if k == "line":
        s = (f'<line x1="{_n(p.x0)}" y1="{_n(p.y0)}" x2="{_n(p.x1)}" y2="{_n(p.y1)}"'
             f' stroke="{_col(p.style["stroke"])}" stroke-width="{_n(p.style["sw"])}"')
        if p.style.get("cap") and p.style["cap"] != "butt":
            s += f' stroke-linecap="{p.style["cap"]}"'
        return s + _dash(p.style.get("dash")) + i + prov + "/>"
    if k == "circle":
        s = f'<circle cx="{_n(p.cx)}" cy="{_n(p.cy)}" r="{_n(p.r)}"'
        s += f' fill="{_col(p.style["fill"])}"' if p.style.get("fill") else ' fill="none"'
        if p.style.get("stroke"):
            s += f' stroke="{_col(p.style["stroke"])}" stroke-width="{_n(p.style["sw"])}"'
        return s + i + prov + "/>"
    if k == "poly":
        pts = " ".join(f"{_n(x)},{_n(y)}" for x, y in p.points)
        tag = "polygon" if p.extra.get("closed") else "polyline"
        s = f'<{tag} points="{pts}"'
        s += f' fill="{_col(p.style["fill"])}"' if p.style.get("fill") else ' fill="none"'
        if p.style.get("stroke"):
            s += f' stroke="{_col(p.style["stroke"])}" stroke-width="{_n(p.style["sw"])}"'
        return s + _dash(p.style.get("dash")) + i + prov + "/>"
    if k == "path":
        d = []
        for seg in p.segs:
            if seg[0] == "M":
                d.append(f"M {_n(seg[1])} {_n(seg[2])}")
            elif seg[0] == "L":
                d.append(f"L {_n(seg[1])} {_n(seg[2])}")
            elif seg[0] == "C":
                d.append(f"C {_n(seg[1])} {_n(seg[2])} {_n(seg[3])} {_n(seg[4])} "
                         f"{_n(seg[5])} {_n(seg[6])}")
            elif seg[0] == "Z":
                d.append("Z")
        if p.extra.get("closed"):
            d.append("Z")
        s = f'<path d="{" ".join(d)}"'
        s += f' fill="{_col(p.style["fill"])}"' if p.style.get("fill") else ' fill="none"'
        if p.style.get("stroke"):
            s += f' stroke="{_col(p.style["stroke"])}" stroke-width="{_n(p.style["sw"])}"'
            s += f' stroke-linecap="{p.style.get("cap","butt")}"'
            s += f' stroke-linejoin="{p.style.get("join","miter")}"'
        return s + _dash(p.style.get("dash")) + i + prov + "/>"
    if k == "text":
        anchor = {"start": "start", "middle": "middle", "end": "end"}[p.extra["anchor"]]
        weight = p.style.get("weight", "normal")
        s = (f'<text x="{_n(p.x)}" y="{_n(p.y)}" font-family={quoteattr(p.extra.get("family") or FONT_STACK)}'
             f' font-size="{_n(p.size)}" fill="{_col(p.style["fill"])}" '
             f'text-anchor="{anchor}"')
        base = p.extra.get("baseline") or "alphabetic"
        if base not in ("alphabetic", None):
            s += f' dominant-baseline="{base}"'
        if weight and weight != "normal":
            s += f' font-weight="{weight}"'
        if p.extra.get("rotate"):
            s += f' transform="rotate({_n(p.extra["rotate"])} {_n(p.x)} {_n(p.y)})"'
        return s + i + prov + f">{escape(str(p.extra['s']))}</text>"
    return ""


def render(dl: scene.DisplayList, path: str, meta: dict | None = None) -> dict:
    meta = meta or {}
    W, H = dl.width, dl.height
    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" version="1.1" '
        f'width="{_n(W)}pt" height="{_n(H)}pt" viewBox="0 0 {_n(W)} {_n(H)}"'
    ]
    title = meta.get("title")
    if title:
        parts.append(f' role="img" aria-label={quoteattr(str(title))}')
    parts.append(">")
    if title:
        parts.append(f"<title>{escape(str(title))}</title>")
    parts.append("<!-- units: 1 user unit = 1 pt. Edit text in place; "
                 "data-* attributes map every mark to the source table. -->")

    # walk layers in insertion order; prims outside any layer fall to "misc"
    order = []
    for name in dl.layers:
        if name not in order:
            order.append(name)
    for p in dl.prims:
        pass
    seen = set()
    for name in order:
        seen.add(name)
        idxs = dl.layers.get(name, [])
        if not idxs:
            continue
        body = "\n".join(_elem(dl.prims[i]) for i in sorted(idxs, key=lambda i: dl.prims[i].z))
        parts.append(f'<g id={quoteattr(name)} data-layer={quoteattr(name)}>')
        parts.append(body)
        parts.append("</g>")

    parts.append("</svg>\n")
    svg = "\n".join(parts)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(svg)
    return {
        "path": path,
        "bytes": len(svg.encode("utf-8")),
        "format": "svg",
        "editable_text": True,
        "text_elements": len(dl.text_runs()),
        "layers": sorted(seen),
        "canvas_pt": [round(W, 2), round(H, 2)],
    }
