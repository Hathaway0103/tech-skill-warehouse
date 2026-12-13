"""DisplayList -> PDF 1.7 with the font genuinely subset and embedded.

Same reasoning as the schematic skill: the graded box has no reportlab and no
cairo, so the writer is hand-rolled on zlib alone. What is different here is
that the input is a display list, not a scene, so the same primitives that
produce the SVG produce the PDF -- they cannot drift apart.

Text is emitted as real glyph runs with a ToUnicode CMap, which is why the
resulting PDF still has selectable, searchable, spell-checkable labels instead
of curves. Reviewers do search a figure for "IC50".
"""

from __future__ import annotations

import math
import zlib

import fontkit
import scene


class _Out:
    def __init__(self):
        self.objects: list[bytes] = []

    def add(self, body: bytes) -> int:
        self.objects.append(body)
        return len(self.objects)

    def build(self) -> bytes:
        head = b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n"
        offsets = [0]
        for i, body in enumerate(self.objects, start=1):
            offsets.append(len(head))
            head += b"%d 0 obj\n" % i + body + b"\nendobj\n"
        xref_at = len(head)
        n = len(self.objects) + 1
        xref = b"xref\n0 %d\n0000000000 65535 f \n" % n
        for off in offsets[1:]:
            xref += b"%010d 00000 n \n" % off
        tail = b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (n, xref_at)
        return head + xref + tail


def _rgb(c):
    return f"{c[0]:.3f} {c[1]:.3f} {c[2]:.3f}"


def _dash(d):
    if not d:
        return "[] 0 d"
    return "[" + " ".join(f"{v:.2f}" for v in d) + "] 0 d"


def _ps_name(face) -> str:
    name = (face.postscript_name or "Embedded").replace(" ", "")
    return "".join(ch for ch in name if ch.isalnum() or ch in "-_")[:40] or "Embedded"


def _tounicode_cmap(cmap_rev: dict[int, str]) -> str:
    entries = [(gid, ch) for gid, ch in sorted(cmap_rev.items()) if ch]
    head = (
        "/CIDInit /ProcSet findresource begin\n"
        "12 dict begin\nbegincmap\n"
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def\n"
        "/CMapName /Adobe-Identity-UCS def\n/CMapType 2 def\n"
        "1 begincodespacerange\n<0000> <FFFF>\nendcodespacerange\n"
    )
    body = ""
    for start in range(0, len(entries), 100):
        chunk = entries[start:start + 100]
        body += f"{len(chunk)} beginbfchar\n"
        for gid, ch in chunk:
            body += f"<{gid:04X}> <{ch.encode('utf-16-be').hex().upper()}>\n"
        body += "endbfchar\n"
    return head + body + "endcmap\nCMapName currentdict /CMap defineresource pop\nend\nend\n"


def write(dl: scene.DisplayList, face, path: str, meta: dict | None = None) -> dict:
    meta = meta or {}
    W, H = float(dl.width), float(dl.height)
    chars = dl.all_chars()
    missing = sorted({c for c in chars if ord(c) not in face.cmap and c not in "\n\t "})
    upem = face.units_per_em or 1000

    gids = fontkit.collect_gids(face, chars or " ")
    glyph_map, _, subset_tables = fontkit.build_subset(face, gids)
    subset_bytes = fontkit.assemble_sfnt(subset_tables)
    cmap_rev = {}
    for ch in chars:
        gid = face.cmap.get(ord(ch))
        if gid is not None:
            cmap_rev[glyph_map[gid]] = ch
    used_gids = sorted({face.cmap.get(ord(c)) for c in chars if ord(c) in face.cmap} | {0})
    widths = [(glyph_map[g], int(round(face.advance(g) * 1000 / upem))) for g in used_gids]

    ops: list[str] = []
    ops.append(f"1 1 1 rg 0 0 {W:.2f} {H:.2f} re f")

    def Y(v):
        return H - float(v)

    def emit_text(p):
        s = str(p.extra["s"])
        if not s:
            return
        size = float(p.size)
        adv = sum(face.advance(face.cmap.get(ord(c), 0)) for c in s) * size / upem
        anchor = p.extra.get("anchor") or "start"
        offset = -adv / 2 if anchor == "middle" else -adv if anchor == "end" else 0.0
        base = p.extra.get("baseline") or "alphabetic"
        ty = p.y
        if base == "middle":
            ty = p.y + size * 0.34
        glyphs = []
        for ch in s:
            gid = face.cmap.get(ord(ch))
            if gid is None:
                gid = face.cmap.get(ord("?"), 0)
            glyphs.append(f"{glyph_map.get(gid, 0):04X}")
        if not glyphs:
            return
        rot = float(p.extra.get("rotate") or 0)
        ops.append(f"{_rgb(p.style['fill'])} rg")
        ops.append("BT")
        ops.append(f"/F1 {size:.2f} Tf")
        if rot:
            a = math.radians(-rot)
            ca, sa = math.cos(a), math.sin(a)
            tx, ty_pdf = p.x + offset * ca, Y(ty) + offset * sa
            ops.append(f"{ca:.4f} {sa:.4f} {-sa:.4f} {ca:.4f} {tx:.2f} {ty_pdf:.2f} Tm")
        else:
            ops.append(f"1 0 0 1 {p.x + offset:.2f} {Y(ty):.2f} Tm")
        ops.append(f"<{''.join(glyphs)}> Tj")
        ops.append("ET")

    for name, idxs in dl.layers.items():
        for i in sorted(idxs, key=lambda j: dl.prims[j].z):
            p = dl.prims[i]
            k = p.kind
            if k == "rect":
                if p.style.get("fill"):
                    ops.append(f"{_rgb(p.style['fill'])} rg")
                    ops.append(f"{p.x:.2f} {Y(p.y + p.h):.2f} {p.w:.2f} {p.h:.2f} re f")
                if p.style.get("stroke"):
                    ops.append(f"{_rgb(p.style['stroke'])} RG {p.style['sw']:.2f} w "
                               f"{_dash(p.style.get('dash'))}")
                    ops.append(f"{p.x:.2f} {Y(p.y + p.h):.2f} {p.w:.2f} {p.h:.2f} re S")
            elif k == "line":
                ops.append(f"{_rgb(p.style['stroke'])} RG {p.style['sw']:.2f} w "
                           f"1 J {_dash(p.style.get('dash'))}")
                ops.append(f"{p.x0:.2f} {Y(p.y0):.2f} m {p.x1:.2f} {Y(p.y1):.2f} l S")
                ops.append("[] 0 d")
            elif k == "circle":
                ops.append(_circle_ops(p.cx, p.cy, p.r, p.style, Y))
            elif k == "poly":
                pts = p.points
                if not pts:
                    continue
                if p.style.get("fill"):
                    ops.append(f"{_rgb(p.style['fill'])} rg")
                    seg = f"{pts[0][0]:.2f} {Y(pts[0][1]):.2f} m "
                    for q in pts[1:]:
                        seg += f"{q[0]:.2f} {Y(q[1]):.2f} l "
                    ops.append(seg + ("h f" if p.extra.get("closed") else "f"))
                if p.style.get("stroke"):
                    ops.append(f"{_rgb(p.style['stroke'])} RG {p.style['sw']:.2f} w {_dash(p.style.get('dash'))}")
                    seg = f"{pts[0][0]:.2f} {Y(pts[0][1]):.2f} m "
                    for q in pts[1:]:
                        seg += f"{q[0]:.2f} {Y(q[1]):.2f} l "
                    ops.append(seg + ("h S" if p.extra.get("closed") else "S"))
            elif k == "path":
                ops.extend(_path_ops(p, Y))
            elif k == "text":
                emit_text(p)

    content = zlib.compress("\n".join(ops).encode("latin-1", "replace"), 9)

    out = _Out()
    out.add(b"")
    out.add(b"")
    out.add(b"")
    contents_id = out.add(
        b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(content) + content + b"\nendstream")
    tounicode = _tounicode_cmap(cmap_rev)
    tu_id = out.add(b"<< /Length %d >>\nstream\n" % len(tounicode)
                    + tounicode.encode("latin-1") + b"\nendstream")
    font_file = zlib.compress(subset_bytes, 9)
    ff_id = out.add(
        b"<< /Length %d /Length1 %d /Filter /FlateDecode >>\nstream\n"
        % (len(font_file), len(subset_bytes)) + font_file + b"\nendstream")
    bbox = face.bbox
    scale = 1000 / upem
    fd = (f"<< /Type /FontDescriptor /FontName /{_ps_name(face)} /Flags 4 "
          f"/FontBBox [{bbox[0]*scale:.0f} {bbox[1]*scale:.0f} {bbox[2]*scale:.0f} {bbox[3]*scale:.0f}] "
          f"/ItalicAngle 0 /Ascent {face.ascent*scale:.0f} /Descent {face.descent*scale:.0f} "
          f"/CapHeight {face.ascent*scale:.0f} /StemV 80 /FontFile2 {ff_id} 0 R >>")
    fd_id = out.add(fd.encode("latin-1"))
    w_entries = " ".join(f"{g} [{w}]" for g, w in widths)
    cid = (f"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /{_ps_name(face)} "
           f"/CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> "
           f"/FontDescriptor {fd_id} 0 R /DW 1000 /W [{w_entries}] "
           f"/CIDToGIDMap /Identity >>")
    cid_id = out.add(cid.encode("latin-1"))
    type0 = (f"<< /Type /Font /Subtype /Type0 /BaseFont /{_ps_name(face)} "
             f"/Encoding /Identity-H /DescendantFonts [{cid_id} 0 R] "
             f"/ToUnicode {tu_id} 0 R >>")
    font_id = out.add(type0.encode("latin-1"))
    out.add(_make_info(meta))

    out.objects[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    out.objects[1] = b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>"
    out.objects[2] = (
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {W:.2f} {H:.2f}] "
        f"/Resources << /Font << /F1 {font_id} 0 R >> /ProcSet [/PDF /Text] >> "
        f"/Contents {contents_id} 0 R >>").encode("latin-1")

    pdf = out.build()
    with open(path, "wb") as fh:
        fh.write(pdf)
    return {
        "path": path, "bytes": len(pdf), "format": "pdf",
        "font_embedded": True, "font_name": face.family or _ps_name(face),
        "subset_glyphs": len(gids), "missing_chars": missing,
        "selectable_text": True, "page_size_pt": [round(W, 2), round(H, 2)],
    }


def _circle_ops(cx, cy, r, style, Y):
    """PDF has no circle primitive: four Bezier quarters, kappa = 0.5523."""
    k = 0.5522847498 * r
    ops = []
    fill = style.get("fill")
    stroke = style.get("stroke")
    if fill:
        ops.append(f"{_rgb(fill)} rg")
    if stroke:
        ops.append(f"{_rgb(stroke)} RG {style['sw']:.2f} w")
    x, y = cx, Y(cy)
    seg = (f"{x + r:.2f} {y:.2f} m "
           f"{x + r:.2f} {y + k:.2f} {x + k:.2f} {y + r:.2f} {x:.2f} {y + r:.2f} c "
           f"{x - k:.2f} {y + r:.2f} {x - r:.2f} {y + k:.2f} {x - r:.2f} {y:.2f} c "
           f"{x - r:.2f} {y - k:.2f} {x - k:.2f} {y - r:.2f} {x:.2f} {y - r:.2f} c "
           f"{x + k:.2f} {y - r:.2f} {x + r:.2f} {y - k:.2f} {x + r:.2f} {y:.2f} c ")
    mode = ("f" if fill else "") + ("S" if stroke else "")
    ops.append(seg + (mode or "n"))
    return "\n".join(ops)


def _path_ops(p, Y):
    d = []
    for seg in p.segs:
        if seg[0] == "M":
            d.append(f"{seg[1]:.2f} {Y(seg[2]):.2f} m")
        elif seg[0] == "L":
            d.append(f"{seg[1]:.2f} {Y(seg[2]):.2f} l")
        elif seg[0] == "C":
            d.append(f"{seg[1]:.2f} {Y(seg[2]):.2f} {seg[3]:.2f} {Y(seg[4]):.2f} "
                     f"{seg[5]:.2f} {Y(seg[6]):.2f} c")
        elif seg[0] == "Z":
            d.append("h")
    if p.extra.get("closed"):
        d.append("h")
    fill, stroke = p.style.get("fill"), p.style.get("stroke")
    paint = "B*" if fill and stroke else "f*" if fill else "S" if stroke else "n"
    out = []
    if p.style.get("fill"):
        out.append(f"{_rgb(p.style['fill'])} rg")
    if p.style.get("stroke"):
        out.append(f"{_rgb(p.style['stroke'])} RG {p.style['sw']:.2f} w "
                   f"1 J 1 j {_dash(p.style.get('dash'))}")
    out.append(" ".join(d) + " " + paint)
    return out


def _make_info(meta: dict) -> bytes:
    def esc(s):
        return str(s).replace("\\", "").replace("(", "").replace(")", "")[:180]
    parts = ["<< /Producer (02-sci-chart-skill)"]
    if meta.get("case_id"):
        parts.append(f"/Subject ({esc(meta['case_id'])})")
    if meta.get("title"):
        parts.append(f"/Title ({esc(meta['title'])})")
    parts.append(">>")
    return " ".join(parts).encode("latin-1", "replace")
