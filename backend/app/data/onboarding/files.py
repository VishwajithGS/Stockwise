"""Reading an uploaded .csv or .xlsx file into text columns.

Every cell is read as text, so the same file gives the same values whether it is
saved as CSV or Excel (dates are interpreted later, per column). The first row
must hold the column headers. Blank cells become None. Columns with no header and
no values are dropped.
"""

import csv
import io
import zipfile
from dataclasses import dataclass, field
from datetime import datetime

import pandas as pd


class FileError(ValueError):
    """The file can't be used. `code` is a stable machine-readable reason."""

    def __init__(self, message: str, code: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


@dataclass
class Table:
    frame: pd.DataFrame  # text cells (object dtype), None for blanks
    columns: list[str]  # headers as shown in the file
    file_type: str  # "csv" or "xlsx"
    sheets: list[str] = field(default_factory=list)
    sheet: str | None = None


XLSX_MAGIC = b"PK\x03\x04"


def file_type(filename: str | None, content: bytes) -> str:
    name = (filename or "").lower()
    if name.endswith((".xlsx", ".xlsm")) or content[:4] == XLSX_MAGIC:
        return "xlsx"
    if name.endswith(".xls"):
        raise FileError("Old Excel files (.xls) aren't supported. Save the file as .xlsx or .csv.", "unsupported_file")
    return "csv"


def _decode(content: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    return content.decode("latin-1")


def _header(value: object, position: int) -> str:
    if isinstance(value, (datetime, pd.Timestamp)):
        # Excel date headers (wide sales files): keep only the date when there is no time.
        ts = pd.Timestamp(value)
        return ts.strftime("%Y-%m-%d") if ts == ts.normalize() else ts.isoformat(sep=" ")
    text = "" if value is None or (isinstance(value, float) and pd.isna(value)) else str(value).strip()
    return text or f"Column {position + 1}"


def _blank(v: object) -> bool:
    return v is None or (isinstance(v, float) and pd.isna(v)) or str(v).strip() == ""


def _build(rows: list[list[object]], file_kind: str, **extra) -> Table:
    """Rows as read (the header is the first non-empty row) into a Table whose
    `__row` column is each row's number in the spreadsheet (1 = first row)."""
    width = max((len(r) for r in rows), default=0)
    rows = [list(r) + [None] * (width - len(r)) for r in rows]
    first = next((i for i, r in enumerate(rows) if not all(_blank(v) for v in r)), None)
    if first is None:
        raise FileError("The file is empty.", "empty_file")
    header = rows[first]
    names, seen, keep = [], {}, []
    data = rows[first + 1:]
    for i, value in enumerate(header):
        name = _header(value, i)
        if name in seen:  # duplicate headers: "Qty", "Qty (2)"
            seen[name] += 1
            name = f"{name} ({seen[name]})"
        else:
            seen[name] = 1
        names.append(name)
        if not _blank(value) or any(not _blank(r[i]) for r in data):
            keep.append(i)  # a column with neither a header nor values is dropped
    cells = {names[i]: [None if _blank(r[i]) else str(r[i]).strip() for r in data] for i in keep}
    frame = pd.DataFrame(cells, dtype=object)
    frame.insert(0, "__row", range(first + 2, first + 2 + len(data)))
    frame = frame[frame[[names[i] for i in keep]].notna().any(axis=1)].reset_index(drop=True)
    return Table(frame=frame, columns=[names[i] for i in keep], file_type=file_kind, **extra)


def read_csv(content: bytes) -> Table:
    text = _decode(content)
    if not text.strip():
        raise FileError("The file is empty.", "empty_file")
    try:
        sep = csv.Sniffer().sniff(text[:20_000], delimiters=",;\t|").delimiter
    except csv.Error:
        sep = ","
    try:
        rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=sep))
    except csv.Error as exc:
        raise FileError("The file could not be read as CSV.", "invalid_file") from exc
    return _build(rows, "csv")


def _cell(value: object) -> object:
    if isinstance(value, datetime):
        ts = pd.Timestamp(value)
        return ts.strftime("%Y-%m-%d") if ts == ts.normalize() else ts.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return value


def read_xlsx(content: bytes, sheet: str | None = None) -> Table:
    from openpyxl import load_workbook

    try:
        book = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except (zipfile.BadZipFile, KeyError, OSError, ValueError) as exc:
        raise FileError("The file could not be read as an Excel workbook.", "invalid_file") from exc
    try:
        sheets = list(book.sheetnames)
        chosen = sheet or sheets[0]
        if chosen not in sheets:
            raise FileError(f"The workbook has no sheet called '{sheet}'.", "unknown_sheet", {"sheets": sheets})
        rows = [[_cell(v) for v in row] for row in book[chosen].iter_rows(values_only=True)]
    finally:
        book.close()
    try:
        return _build(rows, "xlsx", sheets=sheets, sheet=chosen)
    except FileError as exc:
        raise FileError(f"The sheet '{chosen}' is empty.", exc.code, {"sheets": sheets}) from exc


def read_table(content: bytes, filename: str | None, *, sheet: str | None = None,
               max_bytes: int, max_rows: int) -> Table:
    if not content:
        raise FileError("The file is empty.", "empty_file")
    if len(content) > max_bytes:
        raise FileError(f"The file is larger than {max_bytes // 1_000_000} MB.", "file_too_large",
                        {"max_bytes": max_bytes})
    kind = file_type(filename, content)
    table = read_xlsx(content, sheet) if kind == "xlsx" else read_csv(content)
    if table.frame.empty:
        raise FileError("The file has headers but no data rows.", "empty_file")
    if len(table.frame) > max_rows:
        raise FileError(f"The file has more than {max_rows:,} rows.", "too_many_rows", {"max_rows": max_rows})
    return table
