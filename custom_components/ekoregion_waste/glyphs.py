"""Recognise characters that were converted to curves.

Every glyph is rasterised to a small bitmap and compared with the templates in
``glyph_templates.py``. The calendars use a handful of fonts, so a known glyph
matches almost exactly; anything that does not is reported, never guessed.
"""

from __future__ import annotations

from dataclasses import dataclass

from .glyph_templates import TEMPLATES
from .pdf_vector import BBox, Contour, contour_bbox

GRID_W = 10
GRID_H = 14
_MAX_DISTANCE = 16  # differing pixels out of 140
_MIN_MARGIN = 4  # to the second best character


@dataclass(slots=True)
class Glyph:
    """The contours of one character."""

    contours: list[Contour]
    bbox: BBox

    @property
    def width(self) -> float:
        """Return the width in points."""
        return self.bbox[2] - self.bbox[0]

    @property
    def height(self) -> float:
        """Return the height in points."""
        return self.bbox[3] - self.bbox[1]


def group_glyphs(contours: list[Contour]) -> list[Glyph]:
    """Join contours of one text line into characters, from left to right.

    Holes, the dot of an "i" and accents share the horizontal extent of their
    character, neighbouring characters do not.
    """
    boxed = sorted(((contour_bbox(c), c) for c in contours), key=lambda item: item[0][0])
    glyphs: list[Glyph] = []
    for box, contour in boxed:
        if glyphs:
            last = glyphs[-1]
            overlap = min(last.bbox[2], box[2]) - max(last.bbox[0], box[0])
            if overlap > 0.6 * min(last.width, box[2] - box[0]):
                last.contours.append(contour)
                last.bbox = (
                    min(last.bbox[0], box[0]),
                    min(last.bbox[1], box[1]),
                    max(last.bbox[2], box[2]),
                    max(last.bbox[3], box[3]),
                )
                continue
        glyphs.append(Glyph([contour], box))
    return glyphs


def rasterize(glyph: Glyph) -> int:
    """Return the glyph as a GRID_W x GRID_H bitmap (even-odd fill)."""
    x0, y0, x1, y1 = glyph.bbox
    step_x = (x1 - x0) / GRID_W or 1e-6
    step_y = (y1 - y0) / GRID_H or 1e-6
    bits = 0
    for row in range(GRID_H):
        y = y0 + (row + 0.5) * step_y
        crossings: list[float] = []
        for contour in glyph.contours:
            previous = contour[-1]
            for point in contour:
                if (previous[1] <= y) != (point[1] <= y):
                    ratio = (y - previous[1]) / (point[1] - previous[1])
                    crossings.append(previous[0] + ratio * (point[0] - previous[0]))
                previous = point
        crossings.sort()
        for start, end in zip(crossings[::2], crossings[1::2], strict=False):
            for column in range(GRID_W):
                if start <= x0 + (column + 0.5) * step_x < end:
                    bits |= 1 << (row * GRID_W + column)
    return bits


def recognize(glyph: Glyph) -> str | None:
    """Return the character of a glyph, or ``None`` when it is not known."""
    if glyph.height <= 0:
        return None
    bitmap = rasterize(glyph)
    aspect = glyph.width / glyph.height
    scores: dict[str, int] = {}
    for char, template_aspect, template in TEMPLATES:
        if not 0.7 < aspect / template_aspect < 1.43:
            continue
        distance = (bitmap ^ template).bit_count()
        if distance < scores.get(char, _MAX_DISTANCE + 1):
            scores[char] = distance
    if not scores:
        return None
    ranking = sorted(scores.items(), key=lambda item: item[1])
    if len(ranking) > 1 and ranking[1][1] - ranking[0][1] < _MIN_MARGIN and ranking[0][1]:
        return None
    return ranking[0][0]
