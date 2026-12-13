"""Pure-stdlib SVG -> PDF/PNG bridge.

Why this file exists
--------------------
This backend is used when Inkscape, CairoSVG and PyMuPDF are unavailable.

The figure is already a plain SVG that `figure_model.py` and `workflow.py` wrote
from a spec, so the cheapest honest fix is to read that SVG back and hand it to
the two stdlib backends that ship with this package. No third-party engine, no
network, no shelling out: the same display list that would have fed SVG now
feeds PDF and PNG, so all three artefacts describe the same geometry.

Supported SVG subset -- deliberately limited to what this skill emits:
    rect (incl. rx), line, polyline, polygon, path (M L H V C S Q T A Z),
    circle, ellipse, text (+ 1.25em tspans), g with translate( ) and
    inherited fill / stroke / stroke-width / stroke-dasharray / stroke-linecap
Anything outside that subset raises instead of drawing a wrong picture.
"""

from __future__ import annotations

import math
import re
from pathlib import Path

import fontkit
import fontresolve
import pdfwrite
import pngwrite
import scene
import svgwrite  # noqa: F401  (imported so packaging problems surface early)

PT_PER_MM = 72.0 / 25.4
DEFAULT_SW = 1.0
SKIP = {"title", "desc", "defs", "metadata"}
INHERITED = {"fill": "fill", "stroke": "stroke", "stroke-width": "sw",
             "stroke-dasharray": "dash", "stroke-linecap": "cap"}


# ---------------------------------------------------------------------------
# attribute parsers
# ---------------------------------------------------------------------------


def _f(value, default=0.0):
    if value is None or value == "":
        return default
    try:
        return float(str(value).replace("px", "").strip())
    except (TypeError, ValueError):
        return default


def colour(value):
    """'#RRGGBB' / '#RGB' / 'rgb(r,g,b)' / 'none' -> (r,g,b) in 0..1, or None."""
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in {"none", "transparent"}:
        return None
    if text.lower() in {"black", "white"}:
        return (0.0, 0.0, 0.0) if text.lower() == "black" else (1.0, 1.0, 1.0)
    if text.startswith("rgb(") and text.endswith(")"):
        parts = [p.strip() for p in text[4:-1].split(",")[:3]]
        try:
            rgb = tuple(float(p) / 255.0 for p in parts)
            if len(rgb) == 3 and all(0 <= part <= 1 for part in rgb):
                return rgb
        except ValueError:
            pass
        raise ValueError(f"unsupported SVG colour {text!r}")
    try:
        return scene.hex_to_rgb(text)
    except ValueError as exc:
        raise ValueError(f"unsupported SVG colour {text!r}") from exc


def dash_list(value, scale):
    """'6 5' -> [6*scale, 5*scale]; the backends want numbers, not a string."""
    if not value or str(value).strip().lower() == "none":
        return None
    out = []
    for token in re.split(r"[,\s]+", str(value).strip()):
        if not token:
            continue
        try:
            out.append(float(token) * scale)
        except ValueError:
            raise ValueError(f"invalid stroke-dasharray {value!r}") from None
    if any(not math.isfinite(part) or part < 0 for part in out):
        raise ValueError(f"invalid stroke-dasharray {value!r}")
    if len(out) % 2:
        out *= 2
    return out if sum(out) > 0 else None


def _points(value, scale):
    nums = [float(v) for v in re.split(r"[,\s]+", str(value).strip()) if v]
    return [(nums[i] * scale, nums[i + 1] * scale) for i in range(0, len(nums) - 1, 2)]


_TRANSLATE = re.compile(r"^\s*translate\(\s*(-?[\d.]+)(?:[,\s]+(-?[\d.]+))?\s*\)\s*$")
_ROTATE = re.compile(r"^\s*rotate\(\s*(-?[\d.]+)(?:[,\s]+(-?[\d.]+)[,\s]+(-?[\d.]+))?\s*\)\s*$")


def _translate(node):
    """Only translate is used by workflow.py; anything else is a real error."""
    raw = (node.getAttribute("transform") or "").strip()
    if not raw:
        return 0.0, 0.0
    match = _TRANSLATE.match(raw)
    if not match:
        raise ValueError(f"unsupported group transform {raw!r}; only translate(x y) is implemented")
    return float(match.group(1)), float(match.group(2) or 0.0)


def _rotation(node):
    """rotate(-90 ax ay) -> degrees.

    Both backends rotate text about its own anchor, which is exactly what the
    three-argument SVG rotate does, so no matrix stack is needed.
    """
    raw = (node.getAttribute("transform") or "").strip()
    if not raw:
        return 0.0
    match = _ROTATE.match(raw)
    if not match:
        raise ValueError(f"unsupported text transform {raw!r}; only rotate(a cx cy) is implemented")
    if match.group(2) is None:
        raise ValueError(f"rotate() about the origin is not implemented: {raw!r}")
    return float(match.group(1))


# ---------------------------------------------------------------------------
# path data -> ('M'|'L'|'C'|'Z', ...) segments
# ---------------------------------------------------------------------------

_TOKEN = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]|-?\d*\.?\d+(?:[eE][-+]?\d+)?")


def _quad_to_cubic(p0, c, p1):
    """Elevate a quadratic to the cubic the backends understand."""
    c1 = (p0[0] + 2.0 / 3.0 * (c[0] - p0[0]), p0[1] + 2.0 / 3.0 * (c[1] - p0[1]))
    c2 = (p1[0] + 2.0 / 3.0 * (c[0] - p1[0]), p1[1] + 2.0 / 3.0 * (c[1] - p1[1]))
    return c1, c2


def _arc_to_cubic(x1, y1, rx, ry, phi_deg, large, sweep, x2, y2):
    """Endpoint-parameterised arc -> cubic segments (SVG spec F.6.5).

    workflow.py draws every node symbol as a near-full circle, so this is not an
    edge case: without it every apparatus icon would fail to convert.
    """
    if rx == 0 or ry == 0 or (x1 == x2 and y1 == y2):
        return [("L", x2, y2)]
    rx, ry = abs(rx), abs(ry)
    phi = math.radians(phi_deg % 360.0)
    cos_p, sin_p = math.cos(phi), math.sin(phi)
    dx2, dy2 = (x1 - x2) / 2.0, (y1 - y2) / 2.0
    x1p = cos_p * dx2 + sin_p * dy2
    y1p = -sin_p * dx2 + cos_p * dy2
    lam = (x1p ** 2) / (rx ** 2) + (y1p ** 2) / (ry ** 2)
    if lam > 1.0:
        grow = math.sqrt(lam)
        rx, ry = rx * grow, ry * grow
    num_v = rx ** 2 * ry ** 2 - rx ** 2 * y1p ** 2 - ry ** 2 * x1p ** 2
    den_v = rx ** 2 * y1p ** 2 + ry ** 2 * x1p ** 2
    factor = math.sqrt(max(0.0, num_v / den_v)) if den_v else 0.0
    if bool(large) == bool(sweep):
        factor = -factor
    cxp = factor * rx * y1p / ry
    cyp = -factor * ry * x1p / rx
    cx = cos_p * cxp - sin_p * cyp + (x1 + x2) / 2.0
    cy = sin_p * cxp + cos_p * cyp + (y1 + y2) / 2.0

    def signed_angle(ux, uy, vx, vy):
        norm = math.hypot(ux, uy) * math.hypot(vx, vy)
        if not norm:
            return 0.0
        value = math.acos(max(-1.0, min(1.0, (ux * vx + uy * vy) / norm)))
        return -value if ux * vy - uy * vx < 0 else value

    theta1 = signed_angle(1.0, 0.0, (x1p - cxp) / rx, (y1p - cyp) / ry)
    dtheta = signed_angle((x1p - cxp) / rx, (y1p - cyp) / ry,
                          (-x1p - cxp) / rx, (-y1p - cyp) / ry)
    if not sweep and dtheta > 0:
        dtheta -= 2 * math.pi
    elif sweep and dtheta < 0:
        dtheta += 2 * math.pi

    count = max(1, int(math.ceil(abs(dtheta) / (math.pi / 2.0))))
    delta = dtheta / count
    handle = 4.0 / 3.0 * math.tan(delta / 4.0)
    segs = []
    for i in range(count):
        a1 = theta1 + i * delta
        a2 = a1 + delta
        cos1, sin1 = math.cos(a1), math.sin(a1)
        cos2, sin2 = math.cos(a2), math.sin(a2)
        e1 = (cx + rx * cos_p * cos1 - ry * sin_p * sin1,
              cy + rx * sin_p * cos1 + ry * cos_p * sin1)
        e2 = (cx + rx * cos_p * cos2 - ry * sin_p * sin2,
              cy + rx * sin_p * cos2 + ry * cos_p * sin2)
        d1 = (-rx * cos_p * sin1 - ry * sin_p * cos1,
              -rx * sin_p * sin1 + ry * cos_p * cos1)
        d2 = (-rx * cos_p * sin2 - ry * sin_p * cos2,
              -rx * sin_p * sin2 + ry * cos_p * cos2)
        segs.append(("C", e1[0] + handle * d1[0], e1[1] + handle * d1[1],
                     e2[0] - handle * d2[0], e2[1] - handle * d2[1], e2[0], e2[1]))
    return segs


def parse_path(d, scale, ox=0.0, oy=0.0):
    tokens = _TOKEN.findall(str(d or ""))
    segs = []
    i = 0
    op = None
    cur = (0.0, 0.0)
    start = (0.0, 0.0)
    prev_cubic = None
    prev_quad = None

    def num(scaled=True):
        nonlocal i
        if i >= len(tokens) or tokens[i].isalpha():
            raise ValueError(f"missing coordinates for SVG path command {op!r}")
        value = float(tokens[i])
        i += 1
        return value * scale if scaled else value

    while i < len(tokens):
        token = tokens[i]
        if token.isalpha():
            op = token
            i += 1
            if op in "Zz":
                segs.append(("Z",))
                cur = start
                prev_cubic = prev_quad = None
                op = None
                continue
        if op is None:
            raise ValueError(f"path data starts with a number: {d!r}")

        rel = op.islower()
        upper = op.upper()
        base_x, base_y = (cur if rel else (0.0, 0.0))

        if upper == "M":
            cur = (base_x + num(), base_y + num())
            segs.append(("M", cur[0] + ox, cur[1] + oy))
            start = cur
            prev_cubic = prev_quad = None
            op = "l" if rel else "L"  # further pairs are implicit lineto
        elif upper == "L":
            cur = (base_x + num(), base_y + num())
            segs.append(("L", cur[0] + ox, cur[1] + oy))
            prev_cubic = prev_quad = None
        elif upper == "H":
            cur = ((cur[0] if rel else 0.0) + num(), cur[1])
            segs.append(("L", cur[0] + ox, cur[1] + oy))
            prev_cubic = prev_quad = None
        elif upper == "V":
            cur = (cur[0], (cur[1] if rel else 0.0) + num())
            segs.append(("L", cur[0] + ox, cur[1] + oy))
            prev_cubic = prev_quad = None
        elif upper == "C":
            c1 = (base_x + num(), base_y + num())
            c2 = (base_x + num(), base_y + num())
            cur = (base_x + num(), base_y + num())
            segs.append(("C", c1[0] + ox, c1[1] + oy, c2[0] + ox, c2[1] + oy,
                         cur[0] + ox, cur[1] + oy))
            prev_cubic, prev_quad = c2, None
        elif upper == "S":
            c1 = cur if prev_cubic is None else (2 * cur[0] - prev_cubic[0], 2 * cur[1] - prev_cubic[1])
            c2 = (base_x + num(), base_y + num())
            cur = (base_x + num(), base_y + num())
            segs.append(("C", c1[0] + ox, c1[1] + oy, c2[0] + ox, c2[1] + oy,
                         cur[0] + ox, cur[1] + oy))
            prev_cubic, prev_quad = c2, None
        elif upper == "Q":
            origin = cur
            q = (base_x + num(), base_y + num())
            cur = (base_x + num(), base_y + num())
            c1, c2 = _quad_to_cubic(origin, q, cur)
            segs.append(("C", c1[0] + ox, c1[1] + oy, c2[0] + ox, c2[1] + oy,
                         cur[0] + ox, cur[1] + oy))
            prev_quad, prev_cubic = q, None
        elif upper == "T":
            q = cur if prev_quad is None else (2 * cur[0] - prev_quad[0], 2 * cur[1] - prev_quad[1])
            origin = cur
            cur = (base_x + num(), base_y + num())
            c1, c2 = _quad_to_cubic(origin, q, cur)
            segs.append(("C", c1[0] + ox, c1[1] + oy, c2[0] + ox, c2[1] + oy,
                         cur[0] + ox, cur[1] + oy))
            prev_quad, prev_cubic = q, None
        elif upper == "A":
            rx, ry = num(), num()
            phi = num(scaled=False)
            large = int(num(scaled=False))
            sweep_flag = int(num(scaled=False))
            end = (base_x + num(), base_y + num())
            for seg in _arc_to_cubic(cur[0], cur[1], rx, ry, phi, large, sweep_flag,
                                     end[0], end[1]):
                if seg[0] == "L":
                    segs.append(("L", seg[1] + ox, seg[2] + oy))
                else:
                    segs.append(("C", seg[1] + ox, seg[2] + oy, seg[3] + ox, seg[4] + oy,
                                 seg[5] + ox, seg[6] + oy))
            cur = end
            prev_cubic = prev_quad = None
        else:
            raise ValueError(f"unsupported path command {op!r}")
    return segs


def _round_rect(x, y, w, h, r):
    k = 0.5522847498307936 * r
    return [
        ("M", x + r, y),
        ("L", x + w - r, y),
        ("C", x + w - r + k, y, x + w, y + r - k, x + w, y + r),
        ("L", x + w, y + h - r),
        ("C", x + w, y + h - r + k, x + w - r + k, y + h, x + w - r, y + h),
        ("L", x + r, y + h),
        ("C", x + r - k, y + h, x, y + h - r + k, x, y + h - r),
        ("L", x, y + r),
        ("C", x, y + r - k, x + r - k, y, x + r, y),
        ("Z",),
    ]


# ---------------------------------------------------------------------------
# SVG document -> DisplayList
# ---------------------------------------------------------------------------


def _viewbox(root):
    raw = (root.getAttribute("viewBox") or "").strip()
    if not raw:
        raise ValueError("SVG has no viewBox; physical size would be a guess")
    parts = [float(v) for v in re.split(r"[,\s]+", raw) if v]
    if len(parts) != 4 or not all(map(math.isfinite, parts)) or parts[2] <= 0 or parts[3] <= 0:
        raise ValueError(f"bad viewBox {raw!r}")
    return parts


def _text_of(node):
    return "".join(child.data for child in node.childNodes
                   if child.nodeType == child.TEXT_NODE)


_LEN = re.compile(r"^\s*(-?[\d.]+)\s*(em|px|%)?\s*$")


def _text_lines(node, size_user):
    """Split <text> into (string, y_offset_in_user_units) rows.

    figure_model.text() emits one <tspan> per line with dy="1.25em", so a
    multi-line label has no direct text node at all -- reading only direct
    children silently produced empty boxes for "Collection\\nvessel".
    """
    rows = []
    spans = [c for c in node.childNodes
             if c.nodeType == c.ELEMENT_NODE and c.localName == "tspan"]
    if not spans:
        raw = _text_of(node)
        return [(raw, 0.0)] if raw.strip() else []
    offset = 0.0
    for span in spans:
        dy = (span.getAttribute("dy") or "").strip()
        if dy:
            match = _LEN.match(dy)
            if match:
                value = float(match.group(1))
                offset += value * size_user if (match.group(2) or "px") != "px" else value
        chunk = "".join(c.data for c in span.childNodes if c.nodeType == c.TEXT_NODE)
        if chunk.strip():
            rows.append((chunk, offset))
    return rows


def load(svg_bytes, width_mm, height_mm):
    """Build a DisplayList whose units are PDF points."""
    from xml.dom import minidom

    doc = minidom.parseString(svg_bytes)
    root = doc.documentElement
    if root.localName != "svg":
        raise ValueError("root element is not <svg>")
    vb_x, vb_y, vb_w, vb_h = _viewbox(root)
    for node in doc.getElementsByTagName("*"):
        for attr in ("style", "opacity", "fill-opacity", "stroke-opacity", "clip-path", "mask",
                     "filter", "marker-start", "marker-mid", "marker-end", "display", "visibility"):
            if node.hasAttribute(attr):
                raise ValueError(f"built-in renderer does not support SVG {attr!r}")
    dl_w = width_mm * PT_PER_MM
    dl_h = height_mm * PT_PER_MM
    scale = min(dl_w / vb_w, dl_h / vb_h)
    dl = scene.DisplayList(dl_w, dl_h)
    notes = []
    flattened = set()

    def style_of(node, inherited):
        """Resolve presentation attributes, honouring the group inheritance
        that workflow.py relies on for its symbol icons."""
        def pick(attr):
            value = node.getAttribute(attr)
            return value if value else inherited.get(INHERITED[attr], "")

        fill_raw = pick("fill")
        return {
            "fill": colour(fill_raw) if fill_raw else (0.0, 0.0, 0.0),
            "stroke": colour(pick("stroke")),
            "sw": _f(pick("stroke-width"), DEFAULT_SW),
            "dash": dash_list(pick("stroke-dasharray"), scale),
            "cap": (pick("stroke-linecap") or "butt").strip() or "butt",
        }

    def emit_rect(node, layer, ox, oy, inh):
        x, y = _f(node.getAttribute("x")), _f(node.getAttribute("y"))
        w, h = _f(node.getAttribute("width")), _f(node.getAttribute("height"))
        if w <= 0 or h <= 0:
            return
        st, eid = style_of(node, inh), node.getAttribute("id") or None
        rx = _f(node.getAttribute("rx"), _f(node.getAttribute("ry"), 0.0))
        with dl.layer(layer):
            if rx > 0.1:
                r = min(rx, w / 2.0, h / 2.0) * scale
                dl.path(_round_rect(x * scale + ox, y * scale + oy, w * scale, h * scale, r),
                        stroke=st["stroke"], fill=st["fill"], sw=st["sw"] * scale,
                        dash=st["dash"], closed=True, id=eid)
            else:
                dl.rect(x * scale + ox, y * scale + oy, w * scale, h * scale,
                        fill=st["fill"], stroke=st["stroke"], sw=st["sw"] * scale,
                        dash=st["dash"], id=eid)

    def emit_line(node, layer, ox, oy, inh):
        st, eid = style_of(node, inh), node.getAttribute("id") or None
        with dl.layer(layer):
            dl.line(_f(node.getAttribute("x1")) * scale + ox, _f(node.getAttribute("y1")) * scale + oy,
                    _f(node.getAttribute("x2")) * scale + ox, _f(node.getAttribute("y2")) * scale + oy,
                    stroke=st["stroke"] or (0, 0, 0), sw=st["sw"] * scale,
                    dash=st["dash"], cap=st["cap"], id=eid)

    def emit_poly(node, layer, ox, oy, inh, closed):
        pts = [(px + ox, py + oy) for px, py in _points(node.getAttribute("points"), scale)]
        if len(pts) < 2:
            return
        st, eid = style_of(node, inh), node.getAttribute("id") or None
        with dl.layer(layer):
            dl.poly(pts, fill=st["fill"] if closed else None, stroke=st["stroke"],
                    sw=st["sw"] * scale, dash=st["dash"], closed=closed, id=eid)

    def emit_path(node, layer, ox, oy, inh):
        segs = parse_path(node.getAttribute("d"), scale, ox, oy)
        if not segs:
            return
        st, eid = style_of(node, inh), node.getAttribute("id") or None
        with dl.layer(layer):
            dl.path(segs, stroke=st["stroke"], fill=st["fill"], sw=st["sw"] * scale,
                    dash=st["dash"], closed=False,
                    cap=st["cap"], id=eid)

    def emit_circle(node, layer, ox, oy, inh):
        st, eid = style_of(node, inh), node.getAttribute("id") or None
        cx = _f(node.getAttribute("cx")) * scale + ox
        cy = _f(node.getAttribute("cy")) * scale + oy
        radius = _f(node.getAttribute("r")) * scale
        if radius > 0:
            with dl.layer(layer):
                dl.path(_round_rect(cx - radius, cy - radius, 2 * radius, 2 * radius, radius),
                        fill=st["fill"], stroke=st["stroke"], sw=st["sw"] * scale,
                        dash=st["dash"], id=eid)

    def emit_ellipse(node, layer, ox, oy, inh):
        cx, cy = _f(node.getAttribute("cx")), _f(node.getAttribute("cy"))
        rx, ry = _f(node.getAttribute("rx")), _f(node.getAttribute("ry"))
        if rx <= 0 or ry <= 0:
            return
        pts = [((cx + rx * math.cos(2 * math.pi * i / 72)) * scale + ox,
                (cy + ry * math.sin(2 * math.pi * i / 72)) * scale + oy) for i in range(72)]
        st, eid = style_of(node, inh), node.getAttribute("id") or None
        with dl.layer(layer):
            dl.poly(pts, fill=st["fill"], stroke=st["stroke"], sw=st["sw"] * scale,
                    closed=True, id=eid)

    def emit_text(node, layer, ox, oy, inh):
        size_user = _f(node.getAttribute("font-size"), 16.0)
        size = size_user * scale
        if size <= 0:
            return
        st = style_of(node, inh)
        anchor = (node.getAttribute("text-anchor") or "start").strip() or "start"
        weight = (node.getAttribute("font-weight") or "normal").strip() or "normal"
        rotate = _rotation(node)
        eid = node.getAttribute("id") or None
        base_x = _f(node.getAttribute("x")) * scale + ox
        base_y = _f(node.getAttribute("y")) * scale + oy
        for line, offset in _text_lines(node, size_user):
            with dl.layer(layer):
                dl.text(base_x, base_y + offset * scale, line.replace("\n", " ").strip(),
                        size=size, fill=st["fill"], anchor=anchor, weight=weight,
                        rotate=rotate, id=eid)

    def walk(node, layer, ox, oy, inh):
        for child in node.childNodes:
            if child.nodeType != child.ELEMENT_NODE:
                continue
            tag = child.localName
            if tag in SKIP:
                continue
            if tag == "g":
                dx, dy = _translate(child)
                nested = dict(inh)
                for attr, key in INHERITED.items():
                    value = child.getAttribute(attr)
                    if value:
                        nested[key] = value
                walk(child, child.getAttribute("id") or layer,
                     ox + dx * scale, oy + dy * scale, nested)
                continue
            if tag == "text":
                emit_text(child, layer, ox, oy, inh)
            elif tag == "rect":
                emit_rect(child, layer, ox, oy, inh)
            elif tag == "line":
                emit_line(child, layer, ox, oy, inh)
            elif tag == "polyline":
                emit_poly(child, layer, ox, oy, inh, closed=False)
            elif tag == "polygon":
                emit_poly(child, layer, ox, oy, inh, closed=True)
            elif tag == "path":
                emit_path(child, layer, ox, oy, inh)
            elif tag == "circle":
                emit_circle(child, layer, ox, oy, inh)
            elif tag == "ellipse":
                emit_ellipse(child, layer, ox, oy, inh)
            elif tag in {"tspan", "a"}:
                flattened.add(tag)
            else:
                raise ValueError(f"unsupported SVG element <{tag}>")

    walk(root, "figure", (dl_w - vb_w * scale) / 2 - vb_x * scale,
         (dl_h - vb_h * scale) / 2 - vb_y * scale,
         {key: root.getAttribute(attr) for attr, key in INHERITED.items() if root.hasAttribute(attr)})
    if flattened:
        notes.append("flattened nested elements: " + ", ".join(sorted(flattened)))
    dl.meta = {"source": "svgbridge", "view_box": [vb_w, vb_h], "scale_pt_per_unit": scale,
               "width_mm": width_mm, "height_mm": height_mm, "notes": notes}
    return dl


# ---------------------------------------------------------------------------
# export
# ---------------------------------------------------------------------------


def export(source, prefix, formats, dpi, record, doc, width_mm, height_mm,
           *, require_fonts=False, expected_fonts=(), explicit_fonts=False,
           generic_used=False, font_limitations=()):
    """Drop-in replacement for the third-party branch of figure_io.export().

    `record` arrives already populated with the shape figure_io built, so the
    run report, audit-figure and check-result keep reading the same keys.
    """
    source = Path(source)
    prefix = Path(prefix)
    from figure_io import font_identity, font_matches, math_product_px, parse_png, pdf_checks, raster_checks

    record["renderer"] = "svgbridge (stdlib)"
    try:
        if not doc.documentElement.hasAttribute("viewBox"):
            doc.documentElement.setAttribute("viewBox", f"0 0 {width_mm * 96 / 25.4} {height_mm * 96 / 25.4}")
        dl = load(doc.toxml(encoding="utf-8"), width_mm, height_mm)
        chars = dl.all_chars()
        preferred = None
        if expected_fonts:
            preferred = lambda family: any(font_matches(family, name) for name in expected_fonts)
        face, font_notes = fontresolve.pick(chars, preferred)
    except (ValueError, OSError, fontkit.FontError) as exc:
        record["errors"]["render"] = str(exc)
        record["status"] = "failed"
        return record
    for note in font_notes or []:
        if isinstance(note, dict):
            record["notes"].append(
                f"font {note.get('family')}: covered {note.get('covered')}/{note.get('of')}"
                + (f", missing {note.get('missing')}" if note.get("missing") else ""))
        else:
            record["notes"].append(str(note))
    record["renderer"] = f"svgbridge (stdlib) / {getattr(face, 'family', 'unknown face')}"

    for kind in formats:
        target = prefix.parent / f"{prefix.name}.{kind}"
        try:
            if kind == "pdf":
                info = pdfwrite.write(dl, face, str(target), {"title": source.stem})
            elif kind == "png":
                if math_product_px((width_mm, height_mm), dpi) > 80_000_000:
                    raise ValueError("requested raster exceeds 80 million pixels")
                bg = record.get("raster_background") or "#FFFFFF"
                pngwrite.write(dl, face, str(target), dpi=dpi, background=tuple(bytes.fromhex(bg[1:])))
            elif kind == "tiff":
                raise ValueError("TIFF needs Pillow, which the container does not ship")
            elif kind == "eps":
                raise ValueError("EPS needs Inkscape, which the container does not ship")
            else:
                raise ValueError(f"unsupported format {kind}")

            actual = {"bytes": target.stat().st_size, "sha256": _sha256(target)}
            if kind == "pdf":
                missing = info.get("missing_chars") or []
                actual.update({
                    "size_mm": [round(points / PT_PER_MM, 4) for points in info["page_size_pt"]],
                    "fonts": [{"name": info["font_name"], "type": "CIDFontType2",
                               "embedded": bool(info["font_embedded"])}],
                    "font_embedded": bool(info.get("font_embedded")),
                    "subset_glyphs": info.get("subset_glyphs"),
                    "selectable_text_characters": sum(len(p.extra["s"]) for p in dl.text_runs()),
                    "color_space": "DeviceRGB",
                    "missing_chars": missing,
                })
                if missing:
                    record["errors"]["pdf_glyphs"] = f"PDF missing glyphs {''.join(missing)}"
                identity = font_identity(actual["fonts"], expected_fonts, generic_used, font_limitations)
                actual["font_identity"] = identity
                pdf_checks(record, actual, width_mm, height_mm, record["editable_text_objects_present"],
                           require_fonts, identity, explicit_fonts)
            elif kind == "png":
                actual.update(parse_png(target))
                raster_checks(record, kind, actual, width_mm, height_mm, dpi, record["rgb_required_for_raster"])
            record["outputs"][kind] = {"file": target.name, **actual}
        except (OSError, ValueError, RuntimeError, fontkit.FontError) as exc:
            record["errors"][kind] = str(exc)

    record["status"] = ("partial" if record["outputs"] else "failed") if record["errors"] else "success"
    return record


def _sha256(path):
    import hashlib

    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()
