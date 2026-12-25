"""Read CSV exports with unknown encoding and delimiter."""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from pathlib import Path


class TableError(ValueError):
    pass


@dataclass(frozen=True)
class Table:
    headers: list[str]
    rows: list[list[str]]
    ragged: dict[int, list[str]]  # line-ordered row number -> cells, wrong number of cells
    numbers: list[int]  # row number (1 = first data row) for each entry in rows

    def columns(self) -> dict[str, list[str]]:
        return {h: [row[i] for row in self.rows] for i, h in enumerate(self.headers)}


def read_table(path: str | Path) -> Table:
    raw = Path(path).read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", errors="replace")
    first_line = text.split("\n", 1)[0]
    delimiter = max(",;\t|", key=first_line.count)
    records = [r for r in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter) if any(r)]
    if len(records) < 2:
        raise TableError("file has no data rows")
    headers = [h.strip() for h in records[0]]
    if "" in headers or len(set(headers)) != len(headers):
        raise TableError("column headers must be present and unique")
    rows, numbers, ragged = [], [], {}
    for number, record in enumerate(records[1:], start=1):
        if len(record) == len(headers):
            rows.append([cell.strip() for cell in record])
            numbers.append(number)
        else:
            ragged[number] = record
    return Table(headers, rows, ragged, numbers)
