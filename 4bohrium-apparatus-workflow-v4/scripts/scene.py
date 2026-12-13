"""A backend-neutral display list, and the only thing the renderers consume.

Why a display list instead of drawing directly: the same figure has to leave as
SVG (editable), PDF (print) and PNG (eyeball). If each backend walked the chart
spec itself, the three outputs would drift -- the classic failure where the PDF
has 7 bars and the SVG has 6, or the preview disagrees with the vector about
where an error bar sits.

So the pipeline is strictly
    chartspec + data  ->  build.py  ->  DisplayList  ->  {svg,pdf,png}write
and no backend is allowed to know what a bar chart is.

Every primitive carries an optional `ref` saying which source datum produced
it. That is the whole point of the skill: the figure must be traceable back to
the row and column it came from, so the SVG can emit data-row/data-col and the
validator can re-measure the drawing and compare it against the table.

Coordinates are y-down, unit = point (1/72 in), origin at the top-left of the
canvas. Backends convert to their own convention.
"""

from __future__ import annotations

import math

# ---------------------------------------------------------------------------
# colour helpers
# ---------------------------------------------------------------------------


def hex_to_rgb(s: str) -> tuple[float, float, float]:
    s = s.strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) != 6:
        raise ValueError(f"not a hex colour: {s!r}")
    return (int(s[0:2], 16) / 255.0, int(s[2:4], 16) / 255.0, int(s[4:6], 16) / 255.0)


def rgb_to_hex(c) -> str:
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(round(v * 255)))) for v in c[:3])


def mix(c1, c2, t: float):
    return tuple(c1[i] * (1 - t) + c2[i] * t for i in range(3))


def relative_luminance(c) -> float:
    def f(v):
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (f(c[0]), f(c[1]), f(c[2]))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def readable_ink(bg) -> tuple[float, float, float]:
    """Black or white, whichever survives on this fill."""
    return (0.0, 0.0, 0.0) if relative_luminance(bg) > 0.45 else (1.0, 1.0, 1.0)


# ---------------------------------------------------------------------------
# palettes -- colourblind-safe by default, and always validated for contrast
# ---------------------------------------------------------------------------

# Okabe-Ito: distinguishable under deuteranopia/protanopia, which ~8% of male
# readers of a paper have. Defaulting to a rainbow would fail them.
PALETTES = {
    "okabe-ito": ["#0072B2", "#E69F00", "#009E73", "#CC79A7",
                  "#56B4E9", "#D55E00", "#F0E442", "#000000"],
    "muted": ["#4C72B0", "#DD8452", "#55A868", "#C44E52",
              "#8172B3", "#937860", "#DA8BC3", "#8C8C8C"],
    "grayscale": ["#1a1a1a", "#4d4d4d", "#737373", "#999999",
                  "#b3b3b3", "#cccccc", "#666666", "#e0e0e0"],
    # single-hue sequential ramp for heatmaps (low -> high)
    "seq-blue": ["#f7fbff", "#deebf7", "#c6dbef", "#9ecae1", "#6baed6",
                 "#4292c6", "#2171b5", "#08519c", "#08306b"],
    "seq-orange": ["#fff5eb", "#fee6ce", "#fdd0a2", "#fdae6b", "#fd8d3c",
                   "#f16913", "#d94801", "#a63603", "#7f2704"],
}


def palette(name: str, n: int):
    """n colours from a named palette, cycling if asked for more."""
    base = PALETTES.get(name) or PALETTES["okabe-ito"]
    out = [hex_to_rgb(base[i % len(base)]) for i in range(n)]
    return out


def ramp(name: str, n: int):
    """n stops sampled evenly across a sequential ramp."""
    base = [hex_to_rgb(c) for c in PALETTES.get(name, PALETTES["seq-blue"])]
    if n <= 1:
        return [base[len(base) // 2]]
    return [base[int(round(i * (len(base) - 1) / (n - 1)))] for i in range(n)]


# ---------------------------------------------------------------------------
# primitives
# ---------------------------------------------------------------------------


class Prim:
    """One drawing instruction. `ref` ties it back to the source table."""

    __slots__ = ("kind", "ref", "style", "z", "extra")

    def __init__(self, kind: str, ref: dict | None = None, style: dict | None = None,
                 z: int = 0, **extra):
        self.kind = kind
        self.ref = ref or {}
        self.style = style or {}
        self.z = z
        self.extra = extra

    def __getattr__(self, name):
        # attribute-style read for readability at call sites: p.x0, p.fill
        try:
            return self.extra[name]
        except KeyError:
            raise AttributeError(name) from None

    def as_dict(self) -> dict:
        d = {"kind": self.kind, "z": self.z, "style": self.style, "ref": self.ref}
        d.update(self.extra)
        return d

    def __repr__(self):
        return f"<{self.kind} {self.extra.get('id') or ''}>"


class DisplayList:
    """Ordered primitives plus the canvas and the text runs they reference."""

    def __init__(self, width: float, height: float):
        self.width = float(width)
        self.height = float(height)
        self.prims: list[Prim] = []
        self.layers: dict[str, list[int]] = {}
        self._layer = "marks"
        self.meta: dict = {}

    # -- layer handling ---------------------------------------------------
    def layer(self, name: str):
        """Context manager: prims added inside land in this SVG group."""
        outer = self

        class _Ctx:
            def __enter__(self):
                self.prev = outer._layer
                outer._layer = name
                outer.layers.setdefault(name, [])
                return outer

            def __exit__(self, *exc):
                outer._layer = self.prev
                return False

        return _Ctx()

    def add(self, prim: Prim) -> Prim:
        self.prims.append(prim)
        self.layers.setdefault(self._layer, []).append(len(self.prims) - 1)
        return prim

    # -- primitive constructors ------------------------------------------
    def rect(self, x, y, w, h, fill=None, stroke=None, sw=0.6, ref=None,
             dash=None, opacity=1.0, z=0, id=None):
        return self.add(Prim("rect", ref, {"fill": fill, "stroke": stroke, "sw": sw,
                                           "dash": dash, "opacity": opacity},
                             z=z, x=x, y=y, w=w, h=h, id=id))

    def line(self, x0, y0, x1, y1, stroke, sw=0.8, dash=None, ref=None, z=0, id=None,
             cap="butt"):
        return self.add(Prim("line", ref, {"stroke": stroke, "sw": sw, "dash": dash,
                                           "cap": cap},
                             z=z, x0=x0, y0=y0, x1=x1, y1=y1, id=id))

    def path(self, segs, stroke=None, fill=None, sw=0.9, dash=None, ref=None,
             z=0, id=None, closed=False, cap="butt", join="miter"):
        """segs: list of ('M',x,y) ('L',x,y) ('C',x1,y1,x2,y2,x,y) ('Z',)."""
        return self.add(Prim("path", ref, {"stroke": stroke, "fill": fill, "sw": sw,
                                           "dash": dash, "cap": cap, "join": join},
                             z=z, segs=segs, closed=closed, id=id))

    def poly(self, points, fill=None, stroke=None, sw=0.6, dash=None, ref=None,
             z=0, id=None, closed=True):
        return self.add(Prim("poly", ref, {"fill": fill, "stroke": stroke, "sw": sw,
                                           "dash": dash}, z=z, points=points,
                             closed=closed, id=id))

    def circle(self, cx, cy, r, fill=None, stroke=None, sw=0.6, ref=None, z=0, id=None):
        return self.add(Prim("circle", ref, {"fill": fill, "stroke": stroke, "sw": sw},
                             z=z, cx=cx, cy=cy, r=r, id=id))

    def text(self, x, y, s, size=8.0, fill=(0, 0, 0), anchor="start",
             baseline="alphabetic", rotate=0.0, weight="normal", ref=None,
             z=0, id=None, family=None):
        return self.add(Prim("text", ref, {"fill": fill, "weight": weight},
                             z=z, x=x, y=y, s=s, size=size, anchor=anchor,
                             baseline=baseline, rotate=rotate, family=family, id=id))

    # -- queries used by the validator -----------------------------------
    def of_kind(self, *kinds):
        want = set(kinds)
        return [p for p in self.prims if p.kind in want]

    def by_id(self, pid):
        for p in self.prims:
            if p.extra.get("id") == pid:
                return p
        return None

    def text_runs(self):
        return [p for p in self.prims if p.kind == "text"]

    def all_chars(self) -> str:
        return "".join(sorted({c for p in self.prims if p.kind == "text"
                               for c in str(p.extra.get("s", ""))}))

    def save(self, path: str, fmt: str = "json"):
        import json
        payload = {
            "canvas": {"w": self.width, "h": self.height},
            "layers": {k: len(v) for k, v in self.layers.items()},
            "meta": self.meta,
            "prims": [p.as_dict() for p in self.prims],
        }
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=1, default=str)
        return path


# ---------------------------------------------------------------------------
# text metrics
# ---------------------------------------------------------------------------


def text_width(face, s: str, size: float) -> float:
    """Advance width of s at this size, from the real font, in points."""
    if not s:
        return 0.0
    upem = face.units_per_em or 1000
    total = 0
    for ch in s:
        gid = face.cmap.get(ord(ch))
        if gid is None:
            gid = face.cmap.get(ord("?"), 0)
        total += face.advance(gid)
    return total * size / upem


def text_height(face, size: float) -> float:
    upem = face.units_per_em or 1000
    return (face.ascent - face.descent) * size / upem


# ---------------------------------------------------------------------------
# geometry helpers
# ---------------------------------------------------------------------------


def rot(px, py, ox, oy, deg):
    if not deg:
        return px, py
    a = math.radians(deg)
    ca, sa = math.cos(a), math.sin(a)
    dx, dy = px - ox, py - oy
    return ox + dx * ca - dy * sa, oy + dx * sa + dy * ca


def nice_number(x: float, round_: bool = True) -> float:
    """A 'nice' step near x: 1, 2, 2.5, 5, 10 x 10^k."""
    if x <= 0 or not math.isfinite(x):
        return 1.0
    exp = math.floor(math.log10(x))
    frac = x / (10 ** exp)
    if round_:
        if frac < 1.5:
            nf = 1
        elif frac < 2.25:
            nf = 2
        elif frac < 3.5:
            nf = 2.5
        elif frac < 7.5:
            nf = 5
        else:
            nf = 10
    else:
        if frac <= 1:
            nf = 1
        elif frac <= 2:
            nf = 2
        elif frac <= 5:
            nf = 5
        else:
            nf = 10
    return nf * (10 ** exp)


def nice_ticks(lo: float, hi: float, target: int = 6) -> list[float]:
    """Tick values covering [lo, hi] at a readable density."""
    if not (math.isfinite(lo) and math.isfinite(hi)) or hi <= lo:
        return [lo]
    raw = (hi - lo) / max(1, target)
    step = nice_number(raw)
    start = math.ceil(lo / step) * step
    out = []
    v = start
    guard = 0
    while v <= hi + step * 1e-9 and guard < 400:
        # kill float dust like 0.30000000000000004 before it reaches a label
        q = round(v / step)
        out.append(q * step)
        v += step
        guard += 1
    return out
