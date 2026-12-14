"""DisplayList -> PNG, standard library only.

A raster preview is not decoration. The task asks for something a human can
eyeball for occlusion and mis-mapping, and a server has no PDF viewer. So the
same display list is rasterised here: polygons, rects, thick lines, and glyph
outlines filled with even-odd parity so counters in 'o' and 'e' stay open.

Stated limits rather than hidden ones: 8-bit RGB, no gradients, no alpha, no
anti-aliasing beyond the supersampling the caller asks for via --dpi.
"""

from __future__ import annotations

import math
import struct
import zlib

import scene


def _rgb255(c):
    return (max(0, min(255, int(round(c[0] * 255)))),
            max(0, min(255, int(round(c[1] * 255)))),
            max(0, min(255, int(round(c[2] * 255)))))


class Raster:
    def __init__(self, w, h, bg=(255, 255, 255)):
        self.w, self.h = w, h
        self.buf = bytearray(bytes(bg) * (w * h))

    def rect(self, x0, y0, x1, y1, c):
        x0, x1 = int(round(min(x0, x1))), int(round(max(x0, x1)))
        y0, y1 = int(round(min(y0, y1))), int(round(max(y0, y1)))
        x0, y0 = max(0, x0), max(0, y0)
        x1, y1 = min(self.w, x1), min(self.h, y1)
        if x1 <= x0 or y1 <= y0:
            return
        row = bytes(c) * (x1 - x0)
        for y in range(y0, y1):
            i = (y * self.w + x0) * 3
            self.buf[i:i + len(row)] = row

    def hline(self, x0, x1, y, c, thick=1):
        self.rect(x0, y - thick / 2, x1, y + thick / 2, c)

    def vline(self, x, y0, y1, c, thick=1):
        self.rect(x - thick / 2, y0, x + thick / 2, y1, c)

    def line(self, x0, y0, x1, y1, c, thick=1.0, dash=None):
        if dash:
            self._dashed(x0, y0, x1, y1, c, thick, dash)
            return
        dx, dy = x1 - x0, y1 - y0
        steps = int(max(abs(dx), abs(dy))) + 1
        for i in range(steps + 1):
            t = i / steps
            x, y = x0 + dx * t, y0 + dy * t
            if thick <= 1.5:
                self.px(int(round(x)), int(round(y)), c)
            else:
                r = thick / 2
                self.rect(x - r, y - r, x + r, y + r, c)

    def _dashed(self, x0, y0, x1, y1, c, thick, dash):
        L = math.hypot(x1 - x0, y1 - y0)
        if L == 0:
            return
        pos, idx = 0.0, 0
        while pos < L:
            seg = dash[idx % len(dash)]
            if idx % 2 == 0:
                a, b = pos / L, min(L, pos + seg) / L
                self.line(x0 + (x1 - x0) * a, y0 + (y1 - y0) * a,
                          x0 + (x1 - x0) * b, y0 + (y1 - y0) * b, c, thick)
            pos += seg
            idx += 1

    def px(self, x, y, c):
        if 0 <= x < self.w and 0 <= y < self.h:
            i = (y * self.w + x) * 3
            self.buf[i:i + 3] = bytes(c)

    def fill_poly(self, pts, c):
        """Even-odd scanline fill; used for glyphs and polygons alike."""
        self.fill_contours([pts], c)

    def fill_contours(self, contours, c):
        contours = [pts for pts in contours if len(pts) >= 3]
        if not contours:
            return
        ys = [p[1] for pts in contours for p in pts]
        y0 = max(0, int(min(ys)))
        y1 = min(self.h - 1, int(max(ys)) + 1)
        edges = [(a, b) for pts in contours for a, b in zip(pts, pts[1:] + pts[:1])]
        for yy in range(y0, y1 + 1):
            sy = yy + 0.5
            hits = []
            for (ax, ay), (bx, by) in edges:
                if (ay <= sy < by) or (by <= sy < ay):
                    hits.append(ax + (sy - ay) * (bx - ax) / (by - ay))
            if len(hits) < 2:
                continue
            hits.sort()
            for i in range(0, len(hits) - 1, 2):
                self.rect(hits[i], yy, hits[i + 1], yy + 1, c)

    def stroke_poly(self, pts, c, thick=1.0, closed=False, dash=None):
        seq = list(pts) + ([pts[0]] if closed and len(pts) > 2 else [])
        for i in range(len(seq) - 1):
            self.line(seq[i][0], seq[i][1], seq[i + 1][0], seq[i + 1][1], c, thick, dash)

    def save_png(self, path: str, dpi: int = 300):
        raw = bytearray()
        stride = self.w * 3
        for y in range(self.h):
            raw.append(0)
            raw += self.buf[y * stride:(y + 1) * stride]
        comp = zlib.compress(bytes(raw), 9)

        def chunk(tag, data):
            return (struct.pack(">I", len(data)) + tag + data
                    + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

        png = b"\x89PNG\r\n\x1a\n"
        png += chunk(b"IHDR", struct.pack(">IIBBBBB", self.w, self.h, 8, 2, 0, 0, 0))
        ppm = int(round(dpi / 0.0254))
        png += chunk(b"pHYs", struct.pack(">IIB", ppm, ppm, 1))
        png += chunk(b"IDAT", comp)
        png += chunk(b"IEND", b"")
        with open(path, "wb") as fh:
            fh.write(png)
        return len(png)


# ---------------------------------------------------------------------------
# glyph raster (ported from the schematic skill; composite-aware, REPEAT-aware)
# ---------------------------------------------------------------------------


def _f2dot14(data, p):
    return struct.unpack_from(">h", data, p)[0] / 16384.0


def _contours(face, gid, depth=0):
    if depth > 4:
        return []
    try:
        data = face.glyph_data(gid)
    except Exception:
        return []
    if len(data) < 10:
        return []
    ncont = struct.unpack_from(">h", data, 0)[0]

    if ncont < 0:                                   # composite
        polys = []
        p = 10
        while p + 4 <= len(data):
            flags = struct.unpack_from(">H", data, p)[0]
            comp = struct.unpack_from(">H", data, p + 2)[0]
            p += 4
            if flags & 0x0001:
                a1 = struct.unpack_from(">h", data, p)[0]
                a2 = struct.unpack_from(">h", data, p + 2)[0]
                p += 4
            else:
                a1 = struct.unpack_from(">b", data, p)[0]
                a2 = struct.unpack_from(">b", data, p + 1)[0]
                p += 2
            a, b, c, d = 1.0, 0.0, 0.0, 1.0
            if flags & 0x0008:
                a = d = _f2dot14(data, p)
                p += 2
            elif flags & 0x0040:
                a = _f2dot14(data, p)
                d = _f2dot14(data, p + 2)
                p += 4
            elif flags & 0x0080:
                a = _f2dot14(data, p)
                b = _f2dot14(data, p + 2)
                c = _f2dot14(data, p + 4)
                d = _f2dot14(data, p + 6)
                p += 8
            tx, ty = (a1, a2) if flags & 0x0002 else (0, 0)
            for poly in _contours(face, comp, depth + 1):
                polys.append([(a * x + c * y + tx, b * x + d * y + ty) for (x, y) in poly])
            if not flags & 0x0020:
                break
        return polys

    if ncont == 0:
        return []
    ends = [struct.unpack_from(">H", data, 10 + 2 * i)[0] for i in range(ncont)]
    npts = ends[-1] + 1 if ends else 0
    p = 10 + 2 * ncont
    ilen = struct.unpack_from(">H", data, p)[0]
    p += 2 + ilen

    flags = []
    while len(flags) < npts and p < len(data):
        f = data[p]
        p += 1
        flags.append(f)
        if f & 0x08:
            if p >= len(data):
                break
            flags.extend([f] * data[p])
            p += 1
    flags = flags[:npts]
    if len(flags) < npts:
        return []

    xs, v = [], 0
    for f in flags:
        if f & 0x02:
            dx = data[p]
            p += 1
            v += dx if f & 0x10 else -dx
        elif not f & 0x10:
            v += struct.unpack_from(">h", data, p)[0]
            p += 2
        xs.append(v)
    ys, v = [], 0
    for f in flags:
        if f & 0x04:
            dy = data[p]
            p += 1
            v += dy if f & 0x20 else -dy
        elif not f & 0x20:
            v += struct.unpack_from(">h", data, p)[0]
            p += 2
        ys.append(v)

    polys = []
    start = 0
    for e in ends:
        n = e - start + 1
        poly = []
        for k in range(n):
            j = start + (k % n)
            if flags[j] & 0x01:
                poly.append((xs[j], ys[j]))
            else:
                jp = start + ((k - 1) % n)
                jn = start + ((k + 1) % n)
                ax, ay = xs[jp], ys[jp]
                px_, py_ = xs[j], ys[j]
                bx, by = xs[jn], ys[jn]
                for t in (0.25, 0.5, 0.75):
                    mt = 1 - t
                    poly.append((mt * mt * ax + 2 * mt * t * px_ + t * t * bx,
                                 mt * mt * ay + 2 * mt * t * py_ + t * t * by))
        if poly:
            polys.append(poly)
        start = e + 1
    return polys


def _fill_glyph(rast, face, gid, ox, oy, size, color):
    upem = face.units_per_em or 1000
    s = size / upem
    polys = _contours(face, gid)
    if not polys:
        return
    dev = [[(ox + x * s, oy - y * s) for (x, y) in poly] for poly in polys]
    allpts = [pt for poly in dev for pt in poly]
    if not allpts:
        return
    ys = [p[1] for p in allpts]
    y0 = max(0, int(min(ys)) - 1)
    y1 = min(rast.h - 1, int(max(ys)) + 1)
    for yy in range(y0, y1 + 1):
        sy = yy + 0.5
        hits = []
        for poly in dev:
            n = len(poly)
            for i in range(n):
                xa, ya = poly[i]
                xb, yb = poly[(i + 1) % n]
                if (ya <= sy < yb) or (yb <= sy < ya):
                    hits.append(xa + (xb - xa) * (sy - ya) / (yb - ya))
        if len(hits) < 2:
            continue
        hits.sort()
        for i in range(0, len(hits) - 1, 2):
            rast.rect(hits[i], yy, hits[i + 1], yy + 1, color)


def _draw_text(rast, face, text, x, y, size, color, anchor="start", rotate=0.0,
               baseline="alphabetic", scale=1.0):
    if rotate:
        _draw_text_rot(rast, face, text, x, y, size, color, anchor, rotate, scale)
        return
    upem = face.units_per_em or 1000
    total = sum(face.advance(face.cmap.get(ord(c), 0)) for c in text) * size / upem
    cx = x - total / 2 if anchor == "middle" else (x - total if anchor == "end" else x)
    by = y + (size * 0.34 if baseline == "middle" else 0.0)
    for ch in text:
        gid = face.cmap.get(ord(ch), 0)
        _fill_glyph(rast, face, gid, cx, by, size, color)
        cx += face.advance(gid) * size / upem


def _draw_text_rot(rast, face, text, x, y, size, color, anchor, deg, scale):
    """Rotated text: lay it out flat, then rotate the points about the anchor."""
    upem = face.units_per_em or 1000
    total = sum(face.advance(face.cmap.get(ord(c), 0)) for c in text) * size / upem
    cx = x - total / 2 if anchor == "middle" else (x - total if anchor == "end" else x)
    a = math.radians(deg)
    ca, sa = math.cos(a), math.sin(a)

    def T(px, py):
        dx, dy = px - x, py - y
        return x + dx * ca - dy * sa, y + dx * sa + dy * ca

    for ch in text:
        gid = face.cmap.get(ord(ch), 0)
        adv = face.advance(gid) * size / upem
        polys = _contours(face, gid)
        s = size / upem
        allpts = []
        for poly in polys:
            dev = []
            for (gx, gy) in poly:
                px_, py_ = cx + gx * s, y - gy * s
                dev.append(T(px_, py_))
            allpts.append(dev)
        flat = [pt for poly in allpts for pt in poly]
        if flat:
            ys = [p[1] for p in flat]
            y0 = max(0, int(min(ys)) - 1)
            y1 = min(rast.h - 1, int(max(ys)) + 1)
            for yy in range(y0, y1 + 1):
                sy = yy + 0.5
                hits = []
                for poly in allpts:
                    n = len(poly)
                    for i in range(n):
                        xa, ya = poly[i]
                        xb, yb = poly[(i + 1) % n]
                        if (ya <= sy < yb) or (yb <= sy < ya):
                            hits.append(xa + (xb - xa) * (sy - ya) / (yb - ya))
                if len(hits) < 2:
                    continue
                hits.sort()
                for i in range(0, len(hits) - 1, 2):
                    rast.rect(hits[i], yy, hits[i + 1], yy + 1, color)
        cx += adv


def write(dl: scene.DisplayList, face, path: str, dpi: int = 300,
          scale: float | None = None, background=(255, 255, 255)) -> dict:
    W, H = float(dl.width), float(dl.height)
    k = (scale or 1.0) * dpi / 72.0
    r = Raster(int(round(W * k)), int(round(H * k)), background)

    def S(v):
        return v * k

    for _name, idxs in dl.layers.items():
        for i in sorted(idxs, key=lambda j: dl.prims[j].z):
            p = dl.prims[i]
            kind = p.kind
            if kind == "rect":
                if p.style.get("fill"):
                    r.rect(S(p.x), S(p.y), S(p.x + p.w), S(p.y + p.h),
                           _rgb255(p.style["fill"]))
                if p.style.get("stroke"):
                    c = _rgb255(p.style["stroke"])
                    t = max(1.0, p.style["sw"] * k)
                    dash = tuple(v * k for v in p.style["dash"]) if p.style.get("dash") else None
                    x0, y0 = S(p.x), S(p.y)
                    x1, y1 = S(p.x + p.w), S(p.y + p.h)
                    r.line(x0, y0, x1, y0, c, t, dash)
                    r.line(x1, y0, x1, y1, c, t, dash)
                    r.line(x1, y1, x0, y1, c, t, dash)
                    r.line(x0, y1, x0, y0, c, t, dash)
            elif kind == "line":
                dash = tuple(v * k for v in p.style["dash"]) if p.style.get("dash") else None
                r.line(S(p.x0), S(p.y0), S(p.x1), S(p.y1), _rgb255(p.style["stroke"]),
                       max(1.0, p.style["sw"] * k), dash)
            elif kind == "circle":
                _raster_circle(r, S(p.cx), S(p.cy), S(p.r), p.style)
            elif kind in {"poly", "path"}:
                paths = [([(S(x), S(y)) for x, y in points], closed)
                         for points, closed in _subpaths(p)]
                if p.style.get("fill"):
                    r.fill_contours([points for points, _ in paths], _rgb255(p.style["fill"]))
                if p.style.get("stroke"):
                    dash = tuple(value * k for value in p.style["dash"]) if p.style.get("dash") else None
                    for points, closed in paths:
                        r.stroke_poly(points, _rgb255(p.style["stroke"]),
                                      max(1.0, p.style["sw"] * k), closed, dash)
            elif kind == "text":
                _draw_text(r, face, str(p.extra["s"]), S(p.x), S(p.y), S(p.size),
                           _rgb255(p.style["fill"]), p.extra.get("anchor") or "start",
                           float(p.extra.get("rotate") or 0),
                           p.extra.get("baseline") or "alphabetic", scale=k)

    size = r.save_png(path, dpi=dpi)
    return {
        "path": path, "bytes": size, "format": "png",
        "pixels": [r.w, r.h], "dpi": dpi,
        "note": "raster preview for human inspection; SVG/PDF are the deliverables",
    }


def _subpaths(p):
    if p.kind == "poly":
        yield list(p.points), bool(p.extra.get("closed"))
        return
    pts = []
    for seg in p.segs:
        if seg[0] == "M":
            if pts:
                yield pts, False
            pts = [(seg[1], seg[2])]
        elif seg[0] == "Z":
            if pts:
                yield pts, True
                pts = [pts[0]]
        elif seg[0] == "L":
            pts.append((seg[1], seg[2]))
        elif seg[0] == "C":
            # flatten the cubic finely enough for a raster preview
            x0, y0 = pts[-1] if pts else (seg[1], seg[2])
            for t in (0.2, 0.4, 0.6, 0.8, 1.0):
                mt = 1 - t
                pts.append((mt**3 * x0 + 3*mt*mt*t*seg[1] + 3*mt*t*t*seg[3] + t**3*seg[5],
                            mt**3 * y0 + 3*mt*mt*t*seg[2] + 3*mt*t*t*seg[4] + t**3*seg[6]))
    if len(pts) >= 2:
        yield pts, False


def _raster_circle(r, cx, cy, rad, style):
    if style.get("fill"):
        c = _rgb255(style["fill"])
        x0, x1 = int(cx - rad), int(cx + rad)
        y0, y1 = int(cy - rad), int(cy + rad)
        for yy in range(max(0, y0), min(r.h, y1 + 1)):
            dy = yy + 0.5 - cy
            if abs(dy) > rad:
                continue
            dx = math.sqrt(max(0.0, rad * rad - dy * dy))
            r.rect(cx - dx, yy, cx + dx, yy + 1, c)
