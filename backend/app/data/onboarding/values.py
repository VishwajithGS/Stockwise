"""Cleaning numbers and reading dates, per column (vectorised over unique values).

Numbers
    Currency symbols and codes (₹ £ $ € Rs Rs. INR GBP USD EUR), spaces and
    thousand separators are removed: "₹1,200.50" -> 1200.50, "1,20,000" -> 120000
    (Indian grouping). A dot is the decimal mark. "1.200,50" or "12,5" (a comma
    as decimal mark) are not guessed: they become row errors.

Dates
    Each column's format is detected from all its values. The formats tried are
    YYYY-MM-DD, DD-MM-YYYY, DD/MM/YYYY, DD.MM.YYYY, MM/DD/YYYY, MM-DD-YYYY,
    DD-Mon-YYYY, DD Mon YYYY, DD/MM/YY, MM/DD/YY, each with an optional time
    (HH:MM or HH:MM:SS; ISO "T" too). A format is a candidate when it reads
    every value. One candidate: used. Several (e.g. only "03/04/2025"-style
    values, which fit both DD/MM and MM/DD): AMBIGUOUS, and the user must choose;
    nothing is imported on a guess. None: the format reading the most values is
    used and the others become row errors.
"""

import re
from dataclasses import dataclass

import pandas as pd

CURRENCY_TOKENS = re.compile(r"(₹|£|\$|€|\bRs\.?|\bINR\b|\bGBP\b|\bUSD\b|\bEUR\b)", re.IGNORECASE)
PLAIN = re.compile(r"-?\d+(\.\d+)?")
WESTERN = re.compile(r"-?\d{1,3}(,\d{3})+(\.\d+)?")
INDIAN = re.compile(r"-?\d{1,2}(,\d{2})+,\d{3}(\.\d+)?")


def clean_number(value: object) -> tuple[float | None, str | None]:
    """(number, None) or (None, error message). Blank -> (None, None)."""
    if value is None:
        return None, None
    text = CURRENCY_TOKENS.sub("", str(value)).replace("\u00a0", "").replace(" ", "").strip()
    if text in ("", "-"):
        return None, None
    negative = text.startswith("(") and text.endswith(")")
    if negative:
        text = "-" + text[1:-1]
    if PLAIN.fullmatch(text):
        return float(text), None
    if WESTERN.fullmatch(text) or INDIAN.fullmatch(text):
        return float(text.replace(",", "")), None
    if re.fullmatch(r"-?[\d.]+,\d+", text):
        return None, f"'{value}': use a dot for decimals (1200.50), not a comma."
    return None, f"'{value}' is not a number."


def clean_numbers(series: pd.Series) -> tuple[pd.Series, pd.Series]:
    """Vectorised clean_number over a column: (numbers as float, error messages)."""
    uniques = pd.unique(series.dropna())
    cleaned = {u: clean_number(u) for u in uniques}
    numbers = series.map(lambda v: cleaned[v][0] if v in cleaned else None).astype("float64")
    errors = series.map(lambda v: cleaned[v][1] if v in cleaned else None)
    return numbers, errors


# ---------- dates ----------


@dataclass(frozen=True)
class DateFormat:
    key: str  # stable id the user's choice refers to
    label: str  # shown to the user
    pattern: str  # strptime pattern of the date part
    example: str


DATE_FORMATS = (
    DateFormat("YYYY-MM-DD", "YYYY-MM-DD (2025-04-03)", "%Y-%m-%d", "2025-04-03"),
    DateFormat("DD-MM-YYYY", "DD-MM-YYYY (03-04-2025 = 3 April)", "%d-%m-%Y", "03-04-2025"),
    DateFormat("DD/MM/YYYY", "DD/MM/YYYY (03/04/2025 = 3 April)", "%d/%m/%Y", "03/04/2025"),
    DateFormat("DD.MM.YYYY", "DD.MM.YYYY (03.04.2025 = 3 April)", "%d.%m.%Y", "03.04.2025"),
    DateFormat("MM/DD/YYYY", "MM/DD/YYYY (04/03/2025 = 3 April)", "%m/%d/%Y", "04/03/2025"),
    DateFormat("MM-DD-YYYY", "MM-DD-YYYY (04-03-2025 = 3 April)", "%m-%d-%Y", "04-03-2025"),
    DateFormat("DD-Mon-YYYY", "DD-Mon-YYYY (03-Apr-2025)", "%d-%b-%Y", "03-Apr-2025"),
    DateFormat("DD Mon YYYY", "DD Mon YYYY (03 Apr 2025)", "%d %b %Y", "03 Apr 2025"),
    DateFormat("DD/MM/YY", "DD/MM/YY (03/04/25 = 3 April 2025)", "%d/%m/%y", "03/04/25"),
    DateFormat("MM/DD/YY", "MM/DD/YY (04/03/25 = 3 April 2025)", "%m/%d/%y", "04/03/25"),
)
FORMATS_BY_KEY = {f.key: f for f in DATE_FORMATS}
TIME_SUFFIXES = ("", " %H:%M:%S", " %H:%M", "T%H:%M:%S", "T%H:%M", " %H:%M:%S.%f", "T%H:%M:%S.%f")


def parse_with(values: pd.Series, fmt: DateFormat) -> pd.Series:
    """Parse text values with one format (any of the time suffixes). NaT where it fails."""
    text = values.astype("string").str.strip()
    out = pd.Series(pd.NaT, index=values.index, dtype="datetime64[ns]")
    for suffix in TIME_SUFFIXES:
        missing = out.isna() & text.notna()
        if not missing.any():
            break
        out[missing] = pd.to_datetime(text[missing], format=fmt.pattern + suffix, errors="coerce")
    return out


@dataclass
class DateDetection:
    status: str  # "ok", "ambiguous", "partial" or "unreadable"
    format: str | None  # the key used (None when ambiguous or unreadable)
    candidates: list[str]  # formats that read every value (ambiguous: the choices)
    readable: dict[str, int]  # values each format reads


def detect_format(values: pd.Series) -> DateDetection:
    uniques = pd.Series(pd.unique(values.dropna()))
    if uniques.empty:
        return DateDetection("unreadable", None, [], {})
    readable = {f.key: int(parse_with(uniques, f).notna().sum()) for f in DATE_FORMATS}
    total = len(uniques)
    candidates = [k for k, n in readable.items() if n == total]
    if len(candidates) == 1:
        return DateDetection("ok", candidates[0], candidates, readable)
    if len(candidates) > 1:
        # Formats that give the same dates for every value aren't a real choice
        # (e.g. "2025-04-13" never fits two formats; "13/04/2025" fits DD/MM only).
        parsed = {k: parse_with(uniques, FORMATS_BY_KEY[k]) for k in candidates}
        distinct = []
        for k in candidates:
            if not any(parsed[k].equals(parsed[d]) for d in distinct):
                distinct.append(k)
        if len(distinct) == 1:
            return DateDetection("ok", distinct[0], candidates, readable)
        return DateDetection("ambiguous", None, distinct, readable)
    best = max(readable, key=lambda k: (readable[k], -list(FORMATS_BY_KEY).index(k)))
    if readable[best] == 0:
        return DateDetection("unreadable", None, [], readable)
    return DateDetection("partial", best, [best], readable)


def parse_dates(values: pd.Series, fmt_key: str) -> pd.Series:
    """Parse a column with the chosen format, through its unique values."""
    uniques = pd.Series(pd.unique(values.dropna()))
    parsed = dict(zip(uniques, parse_with(uniques, FORMATS_BY_KEY[fmt_key]))) if len(uniques) else {}
    return pd.to_datetime(values.map(lambda v: parsed.get(v, pd.NaT) if v is not None else pd.NaT))


def date_format_options() -> list[dict]:
    return [{"key": f.key, "label": f.label, "example": f.example} for f in DATE_FORMATS]
