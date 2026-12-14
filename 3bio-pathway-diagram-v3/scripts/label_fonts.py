"""CJK label coverage in the generated SVG and rendered PDF."""
import shutil
import subprocess
from collections import Counter


def cjk_counts(text):
    return Counter(c for c in text if any(lo <= ord(c) <= hi for lo, hi in (
        (0x2E80, 0x312F), (0x31A0, 0x31FF), (0x3400, 0x9FFF), (0xAC00, 0xD7AF),
        (0xF900, 0xFAFF), (0xFF01, 0xFF60), (0x20000, 0x323AF))))


def choose_font(chars):
    if shutil.which("fc-list"):
        fields = subprocess.run(["fc-list", ":lang=zh", "family", "charset"],
                                capture_output=True, encoding="utf-8", errors="replace", timeout=25)
        required = {ord(c) for c in chars}
        preferred = ["Noto Sans CJK SC", "Noto Sans SC", "Microsoft YaHei", "Source Han Sans SC"]
        def priority(line):
            name = line.split(":charset=", 1)[0].split(",")[0].strip()
            return (preferred.index(name) if name in preferred else len(preferred), name)
        for line in sorted(fields.stdout.splitlines(), key=priority):
            family, sep, coverage = line.partition(":charset=")
            family = family.split(",")[0].strip()
            if not sep:
                continue
            remaining = required.copy()
            for token in coverage.split():
                limits = token.split("-")
                lo, hi = int(limits[0], 16), int(limits[-1], 16)
                remaining.difference_update(c for c in required if lo <= c <= hi)
                if not remaining:
                    return family
    return "Noto Sans CJK SC, Microsoft YaHei, sans-serif"


def check_pdf(path, expected, fitz):
    if fitz:
        with fitz.open(path) as doc:
            # Exclude .notdef even when its ToUnicode map claims a real character.
            observed = Counter(chr(cp) for page in doc for span in page.get_texttrace()
                               for cp, gid, *_ in span["chars"] if gid > 0 and cp >= 0)
    elif tool := shutil.which("pdftotext"):
        result = subprocess.run([tool, "-enc", "UTF-8", str(path), "-"], capture_output=True,
                                timeout=30, check=True)
        observed = cjk_counts(result.stdout.decode("utf-8"))
    else:
        raise ValueError("CJK verification needs PyMuPDF or pdftotext")
    missing = expected - observed
    if missing:
        raise ValueError(f"missing CJK characters in rendered PDF: {dict(missing)}")
    return {"expected": sum(expected.values()), "verified_characters": sorted(expected)}
