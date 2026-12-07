"""Google Calendar's 11 fixed event colors (colorId -> name, swatch). '' = the calendar's own color."""
EVENT_COLORS: list[tuple[str, str, str]] = [
    ("", "Calendar default", ""),
    ("1", "Lavender", "#a4bdfc"), ("2", "Sage", "#7ae7bf"), ("3", "Grape", "#dbadff"),
    ("4", "Flamingo", "#ff887c"), ("5", "Banana", "#fbd75b"), ("6", "Tangerine", "#ffb878"),
    ("7", "Peacock", "#46d6db"), ("8", "Graphite", "#e1e1e1"), ("9", "Blueberry", "#5484ed"),
    ("10", "Basil", "#51b749"), ("11", "Tomato", "#dc2127"),
]
VALID_IDS = {c[0] for c in EVENT_COLORS}


def normalize(color_id) -> str:
    color_id = str(color_id or "").strip()
    return color_id if color_id in VALID_IDS else ""
