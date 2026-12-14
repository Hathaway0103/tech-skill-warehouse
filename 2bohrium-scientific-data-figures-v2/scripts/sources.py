"""Read source values and build a bidirectional index of editable SVG objects."""

import csv
import hashlib
import json
import math
import re
from collections import defaultdict
from datetime import date, datetime, time
from pathlib import Path


def sha256(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def load_json(path):
    def unique_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"{path}: duplicate JSON key {key!r}")
            result[key] = value
        return result

    return json.loads(Path(path).read_text(encoding="utf-8-sig"),
                      object_pairs_hook=unique_keys)


def write_json(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, allow_nan=False,
                                    indent=2) + "\n", encoding="utf-8")


def number(value, location):
    if isinstance(value, bool):
        raise ValueError(f"{location}: boolean in a numeric field")
    try:
        result = float(str(value).strip().replace("−", "-"))
    except (ValueError, TypeError) as exc:
        raise ValueError(f"{location}: expected a numeric value, got {value!r}") from exc
    if not math.isfinite(result):
        raise ValueError(f"{location}: non-finite numeric value {value!r}")
    return result


def plain(value):
    return value.isoformat() if isinstance(value, (date, datetime, time)) else value


def csv_records(path, options):
    delimiter = options.get("delimiter", "\t" if path.suffix.lower() == ".tsv" else ",")
    if not isinstance(delimiter, str) or len(delimiter) != 1 or delimiter in "\r\n":
        raise ValueError("delimiter must be one non-newline character")
    with path.open("r", encoding=options.get("encoding", "utf-8-sig"), newline="") as stream:
        reader = csv.reader(stream, delimiter=delimiter, strict=True)
        while True:
            line = reader.line_num + 1
            record = next(reader, None)
            if record is None:
                break
            yield line, record


def excel_records(path, options):
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise ValueError("XLSX support requires openpyxl; export the original sheet to CSV or TSV") from exc

    book = load_workbook(path, read_only=True, data_only=True)
    try:
        sheet = book[options["sheet"]]
        for row, cells in enumerate(sheet.iter_rows(), 1):
            errors = [cell.coordinate for cell in cells if cell.data_type == "e"]
            if errors:
                raise ValueError(f"{path}:{sheet.title}!{errors[0]}: Excel error")
            yield row, [plain(cell.value) for cell in cells]
    finally:
        book.close()


class Source:
    def __init__(self, key, options, directory):
        self.key = key
        if not isinstance(options, dict):
            raise ValueError("source options must be an object")
        self.options = options
        if not isinstance(options.get("missing", []), list):
            raise ValueError("missing must list the exact tokens treated as absent")
        self.path = (directory / options["path"]).resolve(strict=True)
        self.hash = sha256(self.path)
        expected = options.get("sha256")
        if expected and expected != self.hash:
            raise ValueError(f"{key}: source checksum differs from the specification")
        self.sheet = options.get("sheet")
        self.rows = self.read()
        self.locator = options.get("locator_column")
        if self.locator and self.locator not in self.columns:
            raise ValueError(f"{key}: unknown source locator column {self.locator!r}")
        if sha256(self.path) != self.hash:
            raise ValueError(f"{key}: source changed while reading")

    def read(self):
        suffix = self.path.suffix.lower()
        if suffix == ".xlsx":
            iterator = excel_records(self.path, self.options)
        elif suffix in (".csv", ".tsv"):
            iterator = csv_records(self.path, self.options)
        else:
            raise ValueError(f"{self.key}: use CSV, TSV or XLSX, got {suffix}")
        header_row = self.options.get("header_row", 1)
        if type(header_row) is not int or header_row < 1:
            raise ValueError(f"{self.key}: header_row must be a positive integer")
        self.columns = {}
        occupied = set()
        records = []
        try:
            for row, cells in iterator:
                if row < header_row:
                    continue
                if row == header_row:
                    self.columns = {str(cell).strip(): i for i, cell in enumerate(cells)
                                    if cell is not None and str(cell).strip()}
                    if len(self.columns) != sum(cell is not None and bool(str(cell).strip()) for cell in cells):
                        raise ValueError(f"{self.key}:{row}: duplicate column names")
                    occupied = set(self.columns.values())
                    continue
                if all(x is None or str(x).strip() == "" for x in cells):
                    continue
                if not self.columns:
                    raise ValueError(f"{self.key}: missing header at row {header_row}")
                extra = [i + 1 for i, value in enumerate(cells)
                         if i not in occupied and value is not None and str(value).strip()]
                if extra:
                    raise ValueError(f"{self.key}:{row}: data in columns without a header {extra}")
                records.append((row, cells))
        finally:
            iterator.close()
        if not records:
            raise ValueError(f"{self.key}: no records after header {header_row}")
        return records

    @property
    def info(self):
        return {"path": self.options["path"], "sha256": self.hash,
                "sheet": self.sheet, "version": self.options.get("version"),
                "origin": self.options.get("origin"), "header_row": self.options.get("header_row", 1),
                "columns": {name: index + 1 for name, index in self.columns.items()}}

    def cell(self, record, column, numeric=False):
        row, cells = record
        if column not in self.columns:
            raise ValueError(f"{self.key}: unknown column {column!r}")
        index = self.columns[column]
        raw = cells[index] if index < len(cells) else None
        value = raw.strip() if isinstance(raw, str) else raw
        missing = [str(token) for token in self.options.get("missing", [])]
        if value is None or value == "" or str(value) in missing:
            value = None
        elif numeric:
            value = number(value, f"{self.key}:{row}:{column}")
        cell = {"source": self.key, "sheet": self.sheet, "row": row,
                "column": column, "column_number": index + 1, "raw": raw}
        if self.locator:
            locator = self.columns[self.locator]
            if locator >= len(cells) or not cells[locator] or not str(cells[locator]).strip():
                raise ValueError(f"{self.key}:{row}: missing original source locator")
            cell["original_locator"] = str(cells[locator]).strip()
        return value, cell


SVG_ID = re.compile(r"[A-Za-z][A-Za-z0-9_-]*\Z")


def identifier(value):
    if not isinstance(value, str) or not SVG_ID.fullmatch(value):
        raise ValueError(f"invalid SVG identifier {value!r}")
    return value


class Index:
    def __init__(self):
        self.marks = {}
        self.reverse = defaultdict(lambda: defaultdict(list))
        self.omitted = []
        self.artists = {}
        self.panel_ids = {}
        self.panel_id = None

    def bind(self, artist, key, kind, values, cells=(), *, citation=None):
        if key in self.marks:
            raise ValueError(f"duplicate graphic object ID {key}")
        if artist is not None:
            artist.set_gid(key)
        self.artists[key] = artist
        self.panel_ids[key] = self.panel_id
        links = []
        seen = set()
        for cell in cells:
            location = f"{cell['row']}:{cell['column_number']}"
            link = (cell["source"], location)
            if link in seen:
                continue
            seen.add(link)
            referrers = self.reverse[cell["source"]][location]
            referrers.append(key)
            links.append(cell)
        self.marks[key] = {"kind": kind, "values": values, "cells": links}
        if citation:
            self.marks[key]["citation"] = citation

    def report(self):
        return {"marks": self.marks, "by_source_cell": self.reverse,
                "omitted_records": self.omitted}
