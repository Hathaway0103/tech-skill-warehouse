"""Minimal TrueType/OpenType parser and subsetter (stdlib only).

Purpose: embed the minimum glyphs actually used by a diagram into the exported
PDF, so the ocean of "font not embedded" rejections disappears, and so the
exported file stays small even with CJK labels.

Only what a static, unhinted, single-face PDF needs is implemented:
  - sfnt table directory
  - head / hhea / hmtx / maxp / cmap(format 4 and 12) / loca / glyf
  - hmtx advance widths
Composite glyphs are kept whole (their components are pulled in as well).

No hinting, no GPOS/GSUB, no vertical metrics. That is intentional: a diagram
label does not need shaping beyond per-glyph placement, and every glyph is
positioned explicitly by the caller.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field


class FontError(Exception):
    pass


def _u16(b, o):
    return struct.unpack_from(">H", b, o)[0]


def _s16(b, o):
    return struct.unpack_from(">h", b, o)[0]


def _u32(b, o):
    return struct.unpack_from(">I", b, o)[0]


def _tag(b, o):
    return b[o:o + 4].decode("latin-1")


@dataclass
class Table:
    tag: str
    offset: int
    length: int
    data: bytes


@dataclass
class Face:
    """A single face read out of a .ttf/.otf/.ttc file."""

    path: str
    index: int
    tables: dict[str, Table]
    units_per_em: int
    bbox: tuple[int, int, int, int]
    ascent: int
    descent: int
    num_glyphs: int
    cmap: dict[int, int]
    advances: list[int]
    is_cff: bool
    family: str = ""
    postscript_name: str = ""
    raw: bytes = field(default=b"", repr=False)

    # ---- glyph geometry -------------------------------------------------
    def glyph_data(self, gid: int) -> bytes:
        """Return the raw glyf entry for gid (empty for blank glyphs)."""
        if self.is_cff:
            raise FontError("CFF-flavoured fonts are not subset by this module")
        loca = self.tables.get("loca")
        glyf = self.tables.get("glyf")
        if loca is None or glyf is None:
            raise FontError("font has no glyf/loca table")
        fmt = ">H" if self._long_loca is False else ">I"
        step = 2 if fmt == ">H" else 4
        if (gid + 1) * step + step > len(loca.data):
            return b""
        a = struct.unpack_from(fmt, loca.data, gid * step)[0] * (2 if fmt == ">H" else 1)
        b = struct.unpack_from(fmt, loca.data, (gid + 1) * step)[0] * (2 if fmt == ">H" else 1)
        if b <= a:
            return b""
        return glyf.data[a:b]

    def composite_components(self, gid: int) -> list[int]:
        """Component gids referenced by a composite glyph, in order."""
        data = self.glyph_data(gid)
        if len(data) < 10:
            return []
        ncont = _s16(data, 0)
        if ncont >= 0:
            return []
        out = []
        pos = 10
        while pos + 4 <= len(data):
            flags = _u16(data, pos)
            comp = _u16(data, pos + 2)
            out.append(comp)
            pos += 4
            pos += 4 if flags & 0x0001 else 2          # ARG_1_AND_2_ARE_WORDS
            if flags & 0x0008:
                pos += 2                                # WE_HAVE_A_SCALE
            elif flags & 0x0040:
                pos += 4                                # X_AND_Y_SCALE
            elif flags & 0x0080:
                pos += 8                                # TWO_BY_TWO
            if not flags & 0x0020:                      # MORE_COMPONENTS
                break
        return out

    def advance(self, gid: int) -> int:
        if 0 <= gid < len(self.advances):
            return self.advances[gid]
        return self.advances[0] if self.advances else 0

    def bbox_of(self, gids) -> tuple[int, int, int, int]:
        xs0, ys0, xs1, ys1 = [], [], [], []
        for gid in gids:
            d = self.glyph_data(gid)
            if len(d) >= 10 and _s16(d, 0) >= 0:
                xs0.append(_s16(d, 2)); ys0.append(_s16(d, 4))
                xs1.append(_s16(d, 6)); ys1.append(_s16(d, 8))
        if not xs0:
            return (0, 0, self.units_per_em, self.units_per_em)
        return (min(xs0), min(ys0), max(xs1), max(ys1))


def _read_ttc_offsets(raw: bytes) -> list[int]:
    if raw[:4] != b"ttcf":
        return [0]
    n = _u32(raw, 8)
    return [_u32(raw, 12 + 4 * i) for i in range(n)]


def load_face(path: str, index: int = 0) -> Face:
    raw = open(path, "rb").read()
    offsets = _read_ttc_offsets(raw)
    if index >= len(offsets):
        raise FontError(f"{path}: face index {index} out of range ({len(offsets)} faces)")
    base = offsets[index]

    version = raw[base:base + 4]
    if version not in (b"\x00\x01\x00\x00", b"OTTO", b"true", b"ttcf"):
        raise FontError(f"{path}: not an sfnt file (magic {version!r})")
    if version == b"ttcf":
        raise FontError(f"{path}: nested collection, pass a resolved face index")

    num_tables = _u16(raw, base + 4)
    tables: dict[str, Table] = {}
    for i in range(num_tables):
        rec = base + 12 + 16 * i
        tag = _tag(raw, rec)
        off = _u32(raw, rec + 8)
        length = _u32(raw, rec + 12)
        tables[tag] = Table(tag, off, length, raw[off:off + length])

    if "head" not in tables:
        raise FontError(f"{path}: missing head table")
    head = tables["head"].data
    units_per_em = _u16(head, 18)
    bbox = (_s16(head, 36), _s16(head, 38), _s16(head, 40), _s16(head, 42))
    long_loca = _s16(head, 50) != 0

    hhea = tables["hhea"].data
    ascent = _s16(hhea, 4)
    descent = _s16(hhea, 6)
    num_hmetrics = _u16(hhea, 34)

    num_glyphs = _u16(tables["maxp"].data, 4) if "maxp" in tables else 0

    advances: list[int] = []
    if "hmtx" in tables:
        hm = tables["hmtx"].data
        last = 0
        for i in range(num_hmetrics):
            if 4 * i + 2 <= len(hm):
                last = _u16(hm, 4 * i)
                advances.append(last)
        while len(advances) < num_glyphs:
            advances.append(last)

    cmap = _parse_cmap(tables.get("cmap"))

    face = Face(
        path=path, index=index, tables=tables,
        units_per_em=units_per_em, bbox=bbox,
        ascent=ascent, descent=descent,
        num_glyphs=num_glyphs, cmap=cmap, advances=advances,
        is_cff="CFF " in tables or "CFF2" in tables,
        raw=raw,
    )
    face._long_loca = long_loca
    face.family = _read_name(raw, tables.get("name"), 1) or ""
    face.postscript_name = _read_name(raw, tables.get("name"), 6) or face.family or "Embedded"
    return face


def _read_name(raw: bytes, table: Table | None, name_id: int) -> str:
    if table is None or len(table.data) < 6:
        return ""
    d = table.data
    try:
        count = _u16(d, 2)
        string_off = _u16(d, 4)
        best = ""
        for i in range(count):
            rec = 6 + 12 * i
            pid, eid, lid, nid, length, off = struct.unpack_from(">HHHHHH", d, rec)
            if nid != name_id:
                continue
            chunk = d[string_off + off: string_off + off + length]
            if pid == 3 or (pid == 0):
                try:
                    s = chunk.decode("utf-16-be")
                except UnicodeDecodeError:
                    continue
            else:
                s = chunk.decode("latin-1", "ignore")
            if s and not best:
                best = s
        return best
    except (struct.error, IndexError):
        return ""


def _parse_cmap(table: Table | None) -> dict[int, int]:
    """Return codepoint -> glyph id, preferring a full-Unicode subtable."""
    if table is None:
        return {}
    d = table.data
    n = _u16(d, 2)
    best_rank, best_off = -1, None
    for i in range(n):
        rec = 4 + 8 * i
        pid, eid, off = struct.unpack_from(">HHI", d, rec)
        fmt = _u16(d, off)
        rank = -1
        if fmt == 12 and (pid, eid) in ((3, 10), (0, 4), (0, 6)):
            rank = 3
        elif fmt == 4 and (pid, eid) in ((3, 1), (0, 3)):
            rank = 2
        elif fmt == 4:
            rank = 1
        elif fmt == 12:
            rank = 2
        if rank > best_rank:
            best_rank, best_off = rank, off
    if best_off is None:
        return {}
    fmt = _u16(d, best_off)
    if fmt == 4:
        return _cmap4(d, best_off)
    if fmt == 12:
        return _cmap12(d, best_off)
    return {}


def _cmap4(d: bytes, off: int) -> dict[int, int]:
    seg2 = _u16(d, off + 6)
    seg = seg2 // 2
    ends = off + 14
    starts = ends + seg2 + 2
    deltas = starts + seg2
    ranges = deltas + seg2
    out: dict[int, int] = {}
    for i in range(seg):
        end = _u16(d, ends + 2 * i)
        start = _u16(d, starts + 2 * i)
        delta = _s16(d, deltas + 2 * i)
        ro = _u16(d, ranges + 2 * i)
        if start == 0xFFFF:
            continue
        for cp in range(start, min(end, 0xFFFE) + 1):
            if ro == 0:
                gid = (cp + delta) & 0xFFFF
            else:
                p = ranges + 2 * i + ro + 2 * (cp - start)
                if p + 2 > len(d):
                    continue
                gid = _u16(d, p)
                if gid:
                    gid = (gid + delta) & 0xFFFF
            if gid:
                out[cp] = gid
    return out


def _cmap12(d: bytes, off: int) -> dict[int, int]:
    ngroups = _u32(d, off + 12)
    out: dict[int, int] = {}
    for i in range(ngroups):
        p = off + 16 + 12 * i
        if p + 12 > len(d):
            break
        start, end, sgid = struct.unpack_from(">III", d, p)
        if end - start > 0x20000:
            continue
        for j in range(end - start + 1):
            out[start + j] = sgid + j
    return out


# ---- subsetting ---------------------------------------------------------

def collect_gids(face: Face, text: str) -> set[int]:
    """gid set for text, with composite components pulled in recursively."""
    seen: set[int] = set()
    stack = [face.cmap.get(ord(ch), 0) for ch in text]
    stack.append(0)
    while stack:
        gid = stack.pop()
        if gid in seen or gid >= face.num_glyphs:
            continue
        seen.add(gid)
        if not face.is_cff:
            stack.extend(face.composite_components(gid))
    return seen


def build_subset(face: Face, gids: set[int]) -> tuple[dict[int, int], bytes, dict[str, bytes]]:
    """Subset glyf/loca and return (old_gid->new_gid, glyf bytes, tables)."""
    ordered = [0] + sorted(g for g in gids if g != 0)
    remap = {old: new for new, old in enumerate(ordered)}

    glyf_parts: list[bytes] = []
    offsets = [0]
    for old in ordered:
        raw = b"" if face.is_cff else face.glyph_data(old)
        if old != 0 and raw:
            raw = bytearray(raw)
            # rewrite component gids so composites point inside the subset
            if _s16(raw, 0) < 0:
                pos = 10
                while pos + 4 <= len(raw):
                    flags = _u16(raw, pos)
                    comp = _u16(raw, pos + 2)
                    new_comp = remap.get(comp, 0)
                    struct.pack_into(">H", raw, pos + 2, new_comp)
                    pos += 4
                    pos += 4 if flags & 0x0001 else 2
                    if flags & 0x0008:
                        pos += 2
                    elif flags & 0x0040:
                        pos += 4
                    elif flags & 0x0080:
                        pos += 8
                    if not flags & 0x0020:
                        break
            raw = bytes(raw)
        glyf_parts.append(raw)
        offsets.append(offsets[-1] + len(raw))

    glyf = b"".join(glyf_parts)
    # long loca keeps the maths simple and costs 2 bytes per glyph
    padded = glyf + b"\x00" * ((4 - len(glyf) % 4) % 4)
    loca = b"".join(struct.pack(">I", o) for o in offsets)

    tables: dict[str, bytes] = {"glyf": padded, "loca": loca + b"\x00" * 4}

    # head: indexToLocFormat = 1
    head = bytearray(face.tables["head"].data[:54])
    struct.pack_into(">h", head, 50, 1)
    struct.pack_into(">I", head, 8, 0)          # checkSumAdjustment -> 0
    tables["head"] = bytes(head)

    # hhea: numberOfHMetrics
    hhea = bytearray(face.tables["hhea"].data[:36])
    struct.pack_into(">H", hhea, 34, min(len(ordered), 0xFFFF))
    tables["hhea"] = bytes(hhea)

    # hmtx: one long metric per retained glyph
    hmtx = b"".join(struct.pack(">Hh", face.advance(old) & 0xFFFF, 0) for old in ordered)
    tables["hmtx"] = hmtx

    # maxp: numGlyphs
    maxp = bytearray(face.tables["maxp"].data)
    if len(maxp) >= 6:
        struct.pack_into(">H", maxp, 4, len(ordered))
    tables["maxp"] = bytes(maxp)

    return remap, glyf, tables


def assemble_sfnt(tables: dict[str, bytes], flavor: int = 0x00010000) -> bytes:
    """Build a valid sfnt binary from a table dict."""
    tags = sorted(tables)
    n = len(tags)
    search_range = 1
    entry_selector = 0
    while search_range * 2 <= n:
        search_range *= 2
        entry_selector += 1
    search_range *= 16
    range_shift = n * 16 - search_range

    offset = 12 + 16 * n
    records = []
    body = b""
    for tag in tags:
        data = tables[tag]
        pad = (4 - len(data) % 4) % 4
        records.append((tag, offset, len(data), data + b"\x00" * pad))
        offset += len(data) + pad
    for tag, off, length, padded in records:
        body += padded

    header = struct.pack(">IHHHH", flavor, n, search_range, entry_selector, range_shift)
    dir_bytes = b"".join(
        struct.pack(">4sIII", tag.encode("latin-1"), 0, off, length)
        for tag, off, length, _ in records
    )
    return header + dir_bytes + body


def strip_to_pdf_tables(face: Face, gids: set[int]) -> bytes:
    """Produce a compact embeddable font: glyf/loca/head/hhea/hmtx/maxp only.

    cmap/name/post are dropped on purpose. PDF viewers never consult them; the
    mapping the page needs travels in the PDF's own ToUnicode CMap.
    """
    if face.is_cff:
        # keep CFF as-is: rewriting a CFF charstring set is out of scope
        keep = [t for t in ("CFF ", "head", "hhea", "hmtx", "maxp") if t in face.tables]
        return assemble_sfnt({t: face.tables[t].data for t in keep}, 0x4F54544F)
    _, _, tables = build_subset(face, gids)
    return assemble_sfnt(tables)
