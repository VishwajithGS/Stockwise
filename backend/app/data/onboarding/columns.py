"""Suggesting which column holds each field.

1. Exact matches on the normalised header ("Item Code" -> "itemcode" is an SKU name).
   Fields are matched in their listed order, so required fields pick first.
2. Close matches for the fields still unmatched (difflib ratio >= 0.85, e.g. "Qnty",
   "Invoice No." or "Sellingprice "), best score first.

A column is suggested for at most one field. The user confirms or changes every
suggestion; nothing is imported on a guess. Columns no field uses are ignored.
"""

from difflib import SequenceMatcher

from app.data.onboarding.fields import Field, header_key

CLOSE_MATCH = 0.85


def suggest(fields: tuple[Field, ...], columns: list[str]) -> dict[str, str | None]:
    keys = {col: header_key(col) for col in columns}
    taken: set[str] = set()
    mapping: dict[str, str | None] = {f.key: None for f in fields}

    for f in fields:  # exact names, in the order each field lists them
        for name in f.names:
            col = next((c for c in columns if c not in taken and keys[c] == name), None)
            if col is not None:
                mapping[f.key] = col
                taken.add(col)
                break

    scored = []
    for f in fields:
        if mapping[f.key] is not None:
            continue
        for col in columns:
            if col in taken or not keys[col]:
                continue
            score = max(SequenceMatcher(None, keys[col], name).ratio() for name in f.names)
            if score >= CLOSE_MATCH:
                scored.append((score, f.key, col))
    for _, key, col in sorted(scored, key=lambda t: -t[0]):
        if mapping[key] is None and col not in taken:
            mapping[key] = col
            taken.add(col)
    return mapping


def check_mapping(fields: tuple[Field, ...], columns: list[str], mapping: dict[str, str | None]) -> list[str]:
    """Problems with a user's mapping: unknown fields or columns, a column used twice."""
    problems = []
    known = {f.key for f in fields}
    for key in mapping:
        if key not in known:
            problems.append(f"'{key}' is not a field of this import.")
    used: dict[str, str] = {}
    for key, col in mapping.items():
        if col is None or key not in known:
            continue
        if col not in columns:
            problems.append(f"The file has no column '{col}'.")
        elif col in used:
            problems.append(f"The column '{col}' is chosen for both {used[col]} and {key}.")
        else:
            used[col] = key
    return problems
