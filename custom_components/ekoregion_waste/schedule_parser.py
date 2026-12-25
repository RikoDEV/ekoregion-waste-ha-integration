"""Turn an Eko-Region calendar PDF into collection dates.

A page holds a table with one row per month and one coloured column per waste
fraction. A cell lists days: ``5,19``, ``7 i 21``, ``1(czw),28`` (a moved day),
``26 (popiół)`` (ash instead of bio) or ``5 (+popiół)`` (ash as well).
Most tables are drawn as curves, some contain real text, some mix both.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
import io
import re
from statistics import median
from typing import Any

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from .glyphs import Glyph, group_glyphs, recognize
from .pdf_vector import Color, Contour, Shape, contour_bbox, page_shapes

METALS_PLASTICS = "metals_plastics"
PAPER = "paper"
GLASS = "glass"
BIO = "bio"
MIXED = "mixed"
ASH = "ash"
BULKY = "bulky"
WASTE_TYPES = (METALS_PLASTICS, PAPER, GLASS, BIO, MIXED, ASH, BULKY)

# Fill colour of a column. The nearest one wins, within a tolerance.
_COLUMN_COLORS: tuple[tuple[Color, str], ...] = (
    ((1.0, 0.93, 0.0), METALS_PLASTICS),
    ((0.51, 0.82, 0.96), PAPER),
    ((0.5, 1.0, 1.0), PAPER),
    ((0.53, 0.75, 0.27), GLASS),
    ((0.5, 1.0, 0.1), GLASS),
    ((0.8, 0.64, 0.49), BIO),
    ((0.7, 0.46, 0.28), BIO),
    ((0.77, 0.78, 0.78), MIXED),
    ((0.88, 0.88, 0.88), ASH),
)
_COLOR_TOLERANCE = 0.3
# Distance between the centres of two digits, relative to the width of a digit
# other than "1": about 1.25 within a number and 1.75 across a space. Widths are
# measured, because some calendars are stretched horizontally.
_DIGIT_PITCH = 1.5
_DIGIT_ASPECT = 0.65  # usual width / height

_MONTH_STEMS = {
    "sty": 1, "lut": 2, "mar": 3, "kwi": 4, "maj": 5, "cze": 6,
    "lip": 7, "sie": 8, "wrz": 9, "paź": 10, "lis": 11, "gru": 12,
}  # fmt: skip
_WEEKDAY_STEMS = {"pon": 0, "pn": 0, "wt": 1, "śr": 2, "cz": 3, "pt": 4, "pi": 4, "so": 5, "sb": 5}

_CELL_TOKEN = re.compile(r"\d+|\([^)]*\)?|\?")
_YEAR = re.compile(r"ODPAD\w*\s+(20\d\d)")
_BULKY = re.compile(r"(?i)(?:zbiórki|odbiór) odpadów wielkogabarytowych(.{0,160})", re.DOTALL)
_FULL_DATE = re.compile(r"\b(\d{1,2})\.(\d{1,2})\.(20\d\d)\b")
_DAY_RANGE = re.compile(r"\b(\d{1,2})\s*-\s*(\d{1,2})\s+([a-ząćęłńóśźż]{3,})")
_ROUTE = re.compile(r"^(?:\d+\s?[A-Za-z]?\b.{0,30}|FIRM.{0,30}|Trasa.{0,30})$", re.IGNORECASE)
_FREQUENCY = re.compile(r"(?i)^(?=.*(?:komunaln|zmieszan)).*\d.*$")


class ScheduleParseError(Exception):
    """The document is not a calendar this integration understands."""


@dataclass(frozen=True, slots=True, order=True)
class Pickup:
    """One collection; ``end`` is inclusive and only differs for bulky waste."""

    start: date
    waste: str
    end: date
    moved: bool = False


@dataclass(slots=True)
class Schedule:
    """The content of one calendar page."""

    year: int
    pickups: list[Pickup]
    wastes: list[str]
    route: str | None = None
    detail: str | None = None
    warnings: list[str] = field(default_factory=list)


@dataclass(slots=True)
class _Entry:
    """A day read from a cell, before the year is known."""

    month: int
    day: int
    waste: str
    weekday: int | None


def _cluster(values: list[float], tolerance: float) -> list[float]:
    groups: list[list[float]] = []
    for value in sorted(values):
        if groups and value - groups[-1][-1] < tolerance:
            groups[-1].append(value)
        else:
            groups.append([value])
    return [sum(group) / len(group) for group in groups]


def _index(borders: list[float], value: float) -> int | None:
    """Return the number of the interval that contains ``value``."""
    if not borders[0] < value < borders[-1]:
        return None
    return sum(value > border for border in borders) - 1


def _classify_color(color: Color) -> str | None:
    distance, waste = min(
        (sum(abs(a - b) for a, b in zip(color, reference, strict=True)), waste)
        for reference, waste in _COLUMN_COLORS
    )
    return waste if distance <= _COLOR_TOLERANCE else None


def _is_box(shape: Shape) -> bool:
    return len(shape.contours) == 1 and len(shape.contours[0]) <= 6


def _find_grid(shapes: list[Shape], width: float) -> tuple[list[float], list[float]]:
    """Return the borders of the 12 month rows and of all columns."""
    unit = width / 298
    bars = [s.bbox for s in shapes if max(s.color) < 0.35 and _is_box(s)]
    vertical = [b for b in bars if b[2] - b[0] < 3 * unit and b[3] - b[1] > 7 * unit]
    columns = _cluster([(b[0] + b[2]) / 2 for b in vertical], 2.5 * unit)
    if len(columns) < 3:
        raise ScheduleParseError("no table found")
    # Only lines that cross the month column separate months; a cell may be
    # split in two by a shorter line.
    month_centre = (columns[0] + columns[1]) / 2
    rows = _cluster(
        [(b[1] + b[3]) / 2 for b in bars if b[3] - b[1] < 3 * unit and b[0] < month_centre < b[2]],
        2.5 * unit,
    )
    if len(rows) < 14:
        raise ScheduleParseError("the table does not have 12 months")
    return rows[-13:], columns


def _column_wastes(shapes: list[Shape], rows: list[float], columns: list[float]) -> dict[int, str]:
    """Identify the columns by the colour of their cells."""
    votes: dict[int, Counter[str]] = defaultdict(Counter)
    for shape in shapes:
        x0, y0, x1, y1 = shape.bbox
        if not _is_box(shape) or min(shape.color) > 0.97 or max(shape.color) < 0.35:
            continue
        if (y0 + y1) / 2 > rows[-1] or y1 - y0 < 5:
            continue
        waste = _classify_color(shape.color)
        if waste is None:
            continue
        for index in range(1, len(columns) - 1):
            centre = (columns[index] + columns[index + 1]) / 2
            if x0 < centre < x1:
                votes[index][waste] += 1
    return {index: counter.most_common(1)[0][0] for index, counter in votes.items()}


def _split_lines(contours: list[Contour]) -> list[list[Contour]]:
    """Split the contours of a cell into text lines."""
    lines: list[list[Contour]] = []
    bottom = float("-inf")
    for contour in sorted(contours, key=lambda item: contour_bbox(item)[1]):
        box = contour_bbox(contour)
        if box[1] > bottom:
            lines.append([])
        lines[-1].append(contour)
        bottom = max(bottom, box[3])
    return lines


def _read_line(contours: list[Contour]) -> list[tuple[Glyph, str]]:
    return [(glyph, recognize(glyph) or "?") for glyph in group_glyphs(contours)]


def _digit_aspect(line: list[tuple[Glyph, str]], default: float) -> float:
    """Return the typical width / height of the digits."""
    ratios = [g.width / g.height for g, char in line if char.isdigit() and char != "1"]
    return median(ratios) if ratios else default


def _line_text(line: list[tuple[Glyph, str]], default_aspect: float) -> str:
    """Join characters, separating numbers that only have a space between them."""
    aspect = _digit_aspect(line, default_aspect)
    text = ""
    previous = 0.0
    for glyph, char in line:
        centre = (glyph.bbox[0] + glyph.bbox[2]) / 2
        if (
            text[-1:].isdigit()
            and char.isdigit()
            and centre - previous > _DIGIT_PITCH * aspect * glyph.height
        ):
            text += " "
        text += char
        previous = centre
    return text


def _outlined_cells(
    shapes: list[Shape], rows: list[float], columns: list[float]
) -> dict[tuple[int, int], list[Contour]]:
    """Collect the character outlines of every cell."""
    row_height = (rows[-1] - rows[0]) / 12
    near = 0.1 * row_height
    found: list[tuple[int, int, float, float, Contour]] = []
    seen: set[tuple[float, ...]] = set()
    for shape in shapes:
        x0, y0, x1, y1 = shape.bbox
        if _is_box(shape) and x1 - x0 > 20 and y1 - y0 > 5:
            # A box painted later hides what was below it.
            found = [f for f in found if not (x0 < f[2] < x1 and y0 < f[3] < y1)]
            continue
        if _is_box(shape) and any(
            low - near < border < high + near
            for borders, low, high in ((columns, x0, x1), (rows, y0, y1))
            for border in borders
        ):
            continue  # a piece of the grid
        for contour in shape.contours:
            box = contour_bbox(contour)
            if box[3] - box[1] > 0.95 * row_height or box[2] - box[0] > 1.5 * row_height:
                continue
            x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
            row, column = _index(rows, y), _index(columns, x)
            key = (*(round(value, 1) for value in box), len(contour))
            if row is None or not column or key in seen:
                continue
            seen.add(key)
            found.append((row, column, x, y, contour))
    cells: dict[tuple[int, int], list[Contour]] = defaultdict(list)
    for row, column, _, _, contour in found:
        cells[row, column].append(contour)
    return cells


def _parse_cell(text: str, waste: str, month: int, warnings: list[str]) -> list[_Entry]:
    """Read the days of one line of a cell."""
    entries: list[_Entry] = []
    pending: list[_Entry] = []
    for token in _CELL_TOKEN.findall(text):
        if token == "?":
            warnings.append(f"unreadable character in month {month}, {waste}: {text!r}")
        elif token[0] == "(":
            note = token.strip("() ").lower()
            if "popi" in note:
                if note.startswith("+"):
                    entries.extend(_Entry(e.month, e.day, ASH, None) for e in pending)
                else:
                    for entry in pending:
                        entry.waste = ASH
            elif pending:
                for stem, weekday in _WEEKDAY_STEMS.items():
                    if note.startswith(stem):
                        pending[-1].weekday = weekday
            pending = []
        elif 1 <= int(token) <= 31:
            entry = _Entry(month, int(token), waste, None)
            entries.append(entry)
            pending.append(entry)
        else:
            warnings.append(f"invalid day {token} in month {month}, {waste}: {text!r}")
    return entries


def _make_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _outlined_year(shapes: list[Shape], top: float, width: float) -> int | None:
    """Read the year from a title that was converted to curves."""
    unit = width / 298
    contours = [
        contour
        for shape in shapes
        for contour in shape.contours
        if not _is_box(shape)
        and (box := contour_bbox(contour))[3] < top
        and box[0] > 75 * unit  # right of the logo
        and box[3] - box[1] < 13 * unit
    ]
    for line in _split_lines(contours):
        match = re.search(r"(?<!\d)20\d\d(?!\d)", _line_text(_read_line(line), _DIGIT_ASPECT))
        if match:
            return int(match[0])
    return None


def _year_from_file_date(metadata: Any) -> int | None:
    """Guess the year from the file date: calendars are published in autumn."""
    match = re.match(r"D:(20\d\d)(\d\d)", str((metadata or {}).get("/ModDate", "")))
    if match is None:
        return None
    return int(match[1]) + (int(match[2]) >= 9)


def _bulky_pickups(text: str, year: int) -> list[Pickup]:
    """Read the bulky waste dates or periods printed below the table."""
    result: set[Pickup] = set()
    for match in _BULKY.finditer(text):
        # Stop at the next sentence about something else.
        note = re.split(r"(?i)uwaga|szczegółow|terminy? płat", match[1])[0]
        for day, month, full_year in _FULL_DATE.findall(note):
            when = _make_date(int(full_year), int(month), int(day))
            if when is not None:
                result.add(Pickup(when, BULKY, when))
        for first, last, month_name in _DAY_RANGE.findall(note):
            month = _MONTH_STEMS.get(month_name[:3])
            if month is None:
                continue
            start = _make_date(year, month, int(first))
            end = _make_date(year, month, int(last))
            if start is not None and end is not None and start <= end:
                result.add(Pickup(start, BULKY, end))
    return sorted(result)


def _title(text: str) -> tuple[str | None, str | None]:
    """Return the route number and the frequency line of the title."""
    route = detail = None
    for line in (raw.strip() for raw in text.splitlines()):
        if "KALENDARZ" in line or len(line) > 160:
            continue
        if route is None and _ROUTE.match(line):
            route = line
        elif detail is None and _FREQUENCY.match(line):
            detail = line
    return route, detail


def parse_page(page: Any, fallback_year: int | None = None) -> Schedule:
    """Read one calendar page."""
    shapes = page_shapes(page)
    height = float(page.mediabox.top)
    left = float(page.mediabox.left)
    rows, columns = _find_grid(shapes, float(page.mediabox.width))
    wastes = _column_wastes(shapes, rows, columns)
    if not wastes:
        raise ScheduleParseError("no waste columns found")

    lines: dict[tuple[int, int], list[str]] = defaultdict(list)
    outlined = {
        key: [_read_line(line) for line in _split_lines(contours)]
        for key, contours in _outlined_cells(shapes, rows, columns).items()
    }
    aspect = _digit_aspect(
        [item for cell in outlined.values() for line in cell for item in line], _DIGIT_ASPECT
    )
    for key, cell_lines in outlined.items():
        lines[key] = [_line_text(line, aspect) for line in cell_lines]

    live: dict[tuple[int, int, int], list[tuple[float, str]]] = defaultdict(list)
    texts: list[tuple[float, float, str]] = []

    def visit(text: str, cm: list[float], tm: list[float], _font: Any, size: float) -> None:
        if not text.strip():
            return
        x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4] - left
        y = height - (tm[4] * cm[1] + tm[5] * cm[3] + cm[5])
        texts.append((y, x, text.strip()))
        middle = y - 0.3 * size
        row, column = _index(rows, middle), _index(columns, x + 1)
        if row is not None and column:
            live[row, column, round(middle)].append((x, text.strip()))

    page.extract_text(visitor_text=visit)
    for (row, column, _), parts in sorted(live.items()):
        lines[row, column].append(" ".join(part for _, part in sorted(parts)))

    warnings: list[str] = []
    entries: list[_Entry] = []
    for (row, column), cell in sorted(lines.items()):
        waste = wastes.get(column)
        for line in cell:
            if waste is None:
                warnings.append(f"text in an unknown column {column}: {line!r}")
            else:
                entries.extend(_parse_cell(line, waste, row + 1, warnings))
    if not entries:
        raise ScheduleParseError("the calendar has no dates")

    # Tables may repeat a header or notes, so join everything outside of it.
    texts.sort(key=lambda item: (round(item[0]), item[1]))
    outside = [item for item in texts if not rows[0] < item[0] < rows[-1]]
    below = " ".join(text for y, _, text in outside if y >= rows[-1])
    above = "\n".join(text for y, _, text in outside if y < rows[0])
    match = _YEAR.search(" ".join(text for _, _, text in outside))
    year = (
        int(match[1])
        if match
        else _outlined_year(shapes, rows[0], float(page.mediabox.width)) or fallback_year
    )
    if year is None:
        raise ScheduleParseError("cannot determine the year of the calendar")

    pickups: dict[tuple[date, str], Pickup] = {}
    for entry in entries:
        day = _make_date(year, entry.month, entry.day)
        if day is None:
            warnings.append(f"no such date: {entry.day}.{entry.month}.{year}")
            continue
        if entry.weekday is not None and day.weekday() != entry.weekday:
            warnings.append(f"{day} is not the weekday printed in the calendar")
        key = (day, entry.waste)
        moved = entry.weekday is not None
        pickups[key] = Pickup(day, entry.waste, day, moved)

    route, detail = _title(above)
    result = sorted([*pickups.values(), *_bulky_pickups(below, year)])
    present = {pickup.waste for pickup in result}
    return Schedule(
        year=year,
        pickups=result,
        wastes=[waste for waste in WASTE_TYPES if waste in present],
        route=route,
        detail=detail,
        warnings=warnings,
    )


def parse_pdf(data: bytes) -> list[Schedule | None]:
    """Read all pages; a page without a calendar gives ``None``."""
    try:
        reader = PdfReader(io.BytesIO(data))
        pages = list(reader.pages)
        fallback_year = _year_from_file_date(reader.metadata)
    except (PyPdfError, ValueError, KeyError, TypeError) as err:
        raise ScheduleParseError(f"cannot open the PDF: {err}") from err

    schedules: list[Schedule | None] = []
    error: Exception | None = None
    for page in pages:
        try:
            schedules.append(parse_page(page, fallback_year))
        except (ScheduleParseError, PyPdfError, ValueError, KeyError, TypeError) as err:
            error = err
            schedules.append(None)
    if not any(schedules):
        raise ScheduleParseError(str(error or "the PDF has no pages"))
    return schedules
