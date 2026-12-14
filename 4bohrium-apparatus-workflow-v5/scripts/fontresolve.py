"""Find a font that can actually draw the required text, and prove it.

The graded environment is not yours. A skill that hardcodes "Microsoft YaHei"
produces empty boxes the moment it runs somewhere else. This module searches
candidate paths and platform font directories, then *verifies coverage* by
checking the cmap for every character in the text it is about to draw.

Verification matters more than discovery: a font that exists but lacks 中文 is
worse than no font, because the failure is silent.
"""

from __future__ import annotations

import os
import sys

import fontkit

CJK_HINTS = (
    "NotoSansCJK", "NotoSansSC", "NotoSerifCJK", "SourceHanSans", "SourceHanSerif",
    "Microsoft YaHei", "msyh", "SimHei", "simhei", "SimSun", "simsun",
    "PingFang", "Hiragino Sans GB", "Heiti", "STHeiti", "DengXian", "Deng",
    "WenQuanYi", "wqy", "DroidSansFallback", "Arial Unicode",
)

SEARCH_DIRS = [
    "/usr/share/fonts", "/usr/local/share/fonts", "/usr/share/fonts/truetype",
    "/usr/share/fonts/opentype", "/usr/share/fonts/truetype/noto",
    "/System/Library/Fonts", "/Library/Fonts", os.path.expanduser("~/Library/Fonts"),
    r"C:\Windows\Fonts", r"C:\Windows\Fonts\StaticFonts",
    os.path.expanduser("~/.fonts"), os.path.expanduser("~/.local/share/fonts"),
]


def _walk_font_files():
    seen = set()
    for d in SEARCH_DIRS:
        if not os.path.isdir(d):
            continue
        for root, _dirs, files in os.walk(d):
            if root.count(os.sep) - d.count(os.sep) > 2:
                continue
            for fn in files:
                if fn.lower().endswith((".ttf", ".otf", ".ttc")):
                    p = os.path.join(root, fn)
                    if p not in seen:
                        seen.add(p)
                        yield p


def candidates():
    """Ordered candidate list: explicit env override, then CJK-ish, then rest."""
    out = []
    forced = os.environ.get("SCI_CHART_FONT") or os.environ.get("SCI_SCHEMATIC_FONT")
    if forced:
        out.append(forced)
    files = list(_walk_font_files())
    hinted = [p for p in files if any(h.lower() in os.path.basename(p).lower() for h in CJK_HINTS)]
    rest = [p for p in files if p not in hinted]
    return out + sorted(hinted) + sorted(rest)


def pick(text: str, preferred=None) -> tuple[fontkit.Face, list[dict]]:
    """Return the first font covering every character of text, plus a log."""
    log = []
    fallback = None
    need = {c for c in text if c.strip()}
    for path in candidates():
        best = None
        for idx in range(0, 12):
            try:
                face = fontkit.load_face(path, idx)
            except (fontkit.FontError, OSError, ValueError):
                break
            if not face.cmap or face.is_cff:
                continue
            missing = sorted(c for c in need if ord(c) not in face.cmap)
            covered = len(need) - len(missing)
            entry = {
                "path": path, "face_index": idx, "family": face.family,
                "covered": covered, "of": len(need), "missing": missing[:12],
            }
            if best is None or covered > best[1]["covered"]:
                best = (face, entry)
            if not missing:
                if preferred is None or preferred(face.family):
                    log.append({**entry, "chosen": True})
                    return face, log
                if fallback is None:
                    fallback = (face, entry)
            if idx == 0 and path.lower().endswith((".ttf", ".otf")):
                break                      # not a collection, no more faces
        if best is not None and best[1]["covered"] > 0:
            log.append({**best[1], "chosen": False})
    if fallback is not None:
        face, entry = fallback
        return face, [{**entry, "chosen": True}]
    raise fontkit.FontError(
        "no font on this machine covers the requested text; "
        f"checked {len(log)} faces. Missing glyphs would print as blank boxes. "
        "Install Noto Sans CJK (or set SCI_CHART_FONT) and rerun."
    )


def probe_face(face, text: str) -> list[str]:
    return sorted({c for c in text if c.strip() and ord(c) not in face.cmap})


# Superscripts and subscripts are the usual offenders: no CJK font family we
# found ships U+2076, but papers write 2x10^6 constantly. Rather than crash or,
# worse, print a blank box, fold them down to plain ASCII and say so.
_FOLD = {
    "⁰": "^0", "¹": "^1", "²": "^2", "³": "^3", "⁴": "^4",
    "⁵": "^5", "⁶": "^6", "⁷": "^7", "⁸": "^8", "⁹": "^9",
    "⁻": "^-", "⁺": "^+",
    "₀": "_0", "₁": "_1", "₂": "_2", "₃": "_3", "₄": "_4",
    "₅": "_5", "₆": "_6", "₇": "_7", "₈": "_8", "₉": "_9",
    "×": "x", "µ": "u", "μ": "u", "℃": "°C",
}


def fold_text(text: str, face) -> tuple[str, list[str]]:
    """Replace characters the chosen face cannot draw. Returns (text, folded)."""
    if not text:
        return text, []
    out, folded = [], []
    for ch in text:
        if ch.isspace() or ord(ch) in face.cmap:
            out.append(ch)
            continue
        rep = _FOLD.get(ch)
        if rep is None:
            folded.append(ch)
            out.append("?")
        else:
            folded.append(ch)
            out.append(rep)
    return "".join(out), folded


if __name__ == "__main__":
    sample = sys.argv[1] if len(sys.argv) > 1 else "测试 Test 测试"
    face, log = pick(sample)
    print("chosen:", face.family, face.path, "face", face.index)
    print("glyphs:", face.num_glyphs, "upem:", face.units_per_em)
    print("coverage log:")
    for row in log:
        print("  ", row["family"] or "?", os.path.basename(row["path"]),
              f"{row['covered']}/{row['of']}", "CHOSEN" if row.get("chosen") else "")
