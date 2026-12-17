def like_pattern(term: str) -> str:
    """Build a '%term%' ILIKE pattern, escaping the user's % and _ characters (escape='\\')."""
    escaped = term.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"
