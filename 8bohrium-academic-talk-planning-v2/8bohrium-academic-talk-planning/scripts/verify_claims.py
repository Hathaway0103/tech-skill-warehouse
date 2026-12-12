"""Recompute explicit CSV bindings and surface unbound numeric text."""
import re
import unicodedata
from decimal import Decimal, DecimalException, ROUND_HALF_UP, localcontext
from pathlib import Path

from objects import csv_content


NUMBER = re.compile(r"[+−-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][+−-]?\d+)?%?|[+−-]?\.\d+(?:[eE][+−-]?\d+)?%?")


def normalized(text):
    return unicodedata.normalize("NFKC", text).replace("−", "-")


def quantity(raw):
    value = Decimal(normalized(raw).replace(",", "").removesuffix("%").strip())
    if not value.is_finite():
        raise ValueError("expected a finite decimal")
    return value


def text_fields(page):
    for name in ("claim", "notes"):
        if page.get(name):
            yield name, page[name], page.get("refs", [])
    if page.get("delivery", {}).get("transition"):
        yield "transition", page["delivery"]["transition"], page.get("refs", [])
    for key, member in (("objects", "text"), ("edits", "after")):
        for number, obj in enumerate(page.get(key, []), 1):
            if member in obj:
                yield f"{key}.{number}", obj[member], obj.get("refs", page.get("refs", []))


def cell(spec, allowed_refs, sources, tables):
    ref = spec["ref"]
    if ref not in allowed_refs:
        raise ValueError(f"source {ref!r} is outside this text field's refs")
    source = sources[ref]
    path = Path(source["file"])
    if path.suffix.lower() != ".csv":
        raise ValueError(f"{ref!r} requires a CSV evidence table")
    delim = source.get("delimiter", ",")
    key = path, delim
    if key not in tables:
        tables[key] = csv_content(path.parent, {"csv": path.name, "delimiter": delim})[0]
    rows = tables[key]
    row = spec["row"]
    if type(row) is not int or not 1 <= row <= len(rows):
        raise ValueError("CSV row must be a 1-based data row (header excluded)")
    column = spec["column"]
    raw = rows[row-1][column].strip()
    unit = source["unit"]
    if not isinstance(unit, str) or not unit.strip():
        raise ValueError(f"{ref!r} requires a source unit")
    if raw.endswith(("%", "％")) and unit != "%":
        raise ValueError("CSV percent value disagrees with source unit")
    return quantity(raw), {"ref": ref, "row": row, "column": column, "raw": raw, "unit": unit}


def compare(binding, token, refs, sources, tables):
    operation = binding.get("op", "value")
    operand_count = {"value": 1, "difference": 2, "absolute_difference": 2, "percent_change": 2}
    operands = binding["cells"]
    if operation not in operand_count or len(operands) != operand_count[operation]:
        raise ValueError("invalid operation or number of source cells")
    pairs = [cell(spec, refs, sources, tables) for spec in operands]
    values, cells = zip(*pairs)
    unit = cells[0]["unit"]
    if any(source["unit"] != unit for source in cells):
        raise ValueError("source cells have different units")
    if operation == "percent_change" and not values[1]:
        raise ValueError("percent change requires a nonzero baseline (second cell)")
    with localcontext() as context:
        context.prec = 50
        expected = values[0]
        if len(values) == 2:
            expected -= values[1]
        if operation == "absolute_difference":
            expected = abs(expected)
        if operation == "percent_change":
            expected = 100 * expected / values[1]
            unit = "%"
        places = binding.get("places")
        if places is not None:
            if type(places) is not int or not 0 <= places <= 12:
                raise ValueError("places must be an integer from 0 to 12")
            expected = expected.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    declared_unit = binding["unit"]
    if declared_unit != unit or token.endswith("%") != (unit == "%"):
        raise ValueError(f"the bound number and declared unit must represent {unit!r}")
    return {"status": "verified" if quantity(token) == expected else "mismatch",
            "op": operation, "unit": unit, "expected": str(expected), "cells": cells}


def page_checks(page, sources, tables):
    fields = {key: (normalized(value), refs) for key, value, refs in text_fields(page)}
    checks, covered = [], set()
    for binding in page.get("numeric_checks", []):
        field, span = binding["field"], normalized(binding["span"])
        record = {"field": field, "span": binding["span"]}
        try:
            text, refs = fields[field]
            start = text.find(span)
            tokens = [match for match in NUMBER.finditer(text)
                      if start <= match.start() < match.end() <= start + len(span)]
            if not span or start < 0 or text.find(span, start+1) >= 0 or len(tokens) != 1:
                raise ValueError("span must occur exactly once and contain one whole numeric token")
            token = tokens[0]
            key = field, token.start()
            covered.add(key)
            record["number"] = token[0]
            if "label" in binding and "cells" not in binding:
                if not isinstance(binding["label"], str) or not binding["label"].strip():
                    raise ValueError("label needs a reason")
                record.update(status="label", reason=binding["label"])
            else:
                record.update(compare(binding, token[0], refs, sources, tables))
        except (ValueError, KeyError, TypeError, DecimalException, OSError) as exc:
            record.update(status="invalid_binding", reason=str(exc))
        checks.append(record)
    for field, (text, refs) in fields.items():
        for token in NUMBER.finditer(text):
            if (field, token.start()) not in covered:
                checks.append({"field": field, "number": token[0], "status": "review",
                               "context": text[max(token.start()-20, 0):token.end()+20], "refs": refs})
    return checks


def verify(plan, sources):
    tables = {}
    return [page_checks(page, sources, tables) for page in plan["slides"]]


def needs_review(check):
    return check["status"] in {"review", "mismatch", "invalid_binding"}
