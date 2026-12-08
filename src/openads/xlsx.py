"""Minimal .xlsx reader, standard library only.

An .xlsx file is a zip of XML files: one per sheet, plus a shared string
table. Reads cell values as text (numbers keep their text form, e.g. "1.0")
so callers decide types. No formulas, styles or merged cells are needed for
platform report exports, so they are ignored.
"""

import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

_M = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_MAX_UNCOMPRESSED = 200 * 1024 * 1024  # refuse zip bombs


def _column(ref: str) -> int:
    n = 0
    for ch in re.match(r"[A-Z]+", ref).group(0):
        n = n * 26 + ord(ch) - 64
    return n - 1


def _text(node) -> str:
    return "".join(t.text or "" for t in node.iter(f"{_M}t"))


def read_workbook(path: Path) -> dict[str, list[list[str]]]:
    """Return {sheet name: rows}, each row a list of cell texts with empty cells as ""."""
    with zipfile.ZipFile(path) as z:
        if sum(i.file_size for i in z.infolist()) > _MAX_UNCOMPRESSED:
            raise ValueError("Spreadsheet is too large to be a report export.")
        names = set(z.namelist())
        shared = []
        if "xl/sharedStrings.xml" in names:
            shared = [_text(si) for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall(f"{_M}si")]
        rels = {r.get("Id"): r.get("Target") for r in ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))}
        sheets: dict[str, list[list[str]]] = {}
        for sheet in ET.fromstring(z.read("xl/workbook.xml")).find(f"{_M}sheets"):
            target = rels[sheet.get(f"{_R}id")].lstrip("/")
            target = target if target.startswith("xl/") else f"xl/{target}"
            rows = []
            for row in ET.fromstring(z.read(target)).find(f"{_M}sheetData").findall(f"{_M}row"):
                cells: dict[int, str] = {}
                for c in row.findall(f"{_M}c"):
                    kind, value = c.get("t"), c.find(f"{_M}v")
                    if kind == "s" and value is not None:
                        text = shared[int(value.text)]
                    elif kind == "inlineStr":
                        text = _text(c)
                    else:
                        text = value.text if value is not None and value.text else ""
                    cells[_column(c.get("r"))] = text.strip()
                rows.append([cells.get(i, "") for i in range(max(cells) + 1)] if cells else [])
            sheets[sheet.get("name")] = rows
        return sheets
