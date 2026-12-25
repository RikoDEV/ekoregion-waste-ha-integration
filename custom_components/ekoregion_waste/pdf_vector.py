"""Minimal interpreter for the vector part of a PDF page.

The Eko-Region calendars are exported from CorelDRAW with most of the table
converted to curves, so no text extractor can see the dates. This module
replays the path operators of a content stream and returns the filled shapes
with their colour, which ``schedule_parser`` turns into a table.

Only the standard library is used here; ``pypdf`` just opens the file.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
import re
from typing import Any

type Point = tuple[float, float]
type Contour = list[Point]
type Matrix = tuple[float, float, float, float, float, float]
type Color = tuple[float, float, float]
type BBox = tuple[float, float, float, float]

IDENTITY: Matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
_CURVE_STEPS = (0.25, 0.5, 0.75, 1.0)
_MAX_FORM_DEPTH = 8

_TOKEN = re.compile(
    rb"(?P<num>[+-]?(?:\d+\.?\d*|\.\d+))(?=[\s/\[\]<>(){}%]|$)"
    rb"|(?P<name>/[^\s/\[\]<>(){}%]*)"
    rb"|(?P<op>[A-Za-z'\"][A-Za-z0-9*]*)"
    rb"|(?P<str>\()"
    rb"|(?P<dict><<|>>)"
    rb"|(?P<hex><[0-9A-Fa-f\s]*>)"
    rb"|(?P<comment>%[^\r\n]*)"
    rb"|(?P<other>[\[\]{}])"
)
_STRING_PART = re.compile(rb"\\.|[()]", re.DOTALL)
_INLINE_IMAGE_END = re.compile(rb"\sEI(?=\s|$)")


@dataclass(slots=True)
class Shape:
    """One filled path, in PDF points with the origin in the top left corner."""

    contours: list[Contour]
    color: Color
    bbox: BBox


def contour_bbox(points: Contour) -> BBox:
    """Return the bounding box of a contour."""
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    return min(xs), min(ys), max(xs), max(ys)


def _multiply(left: Matrix, right: Matrix) -> Matrix:
    a, b, c, d, e, f = left
    g, h, i, j, k, m = right
    return (
        a * g + b * i,
        a * h + b * j,
        c * g + d * i,
        c * h + d * j,
        e * g + f * i + k,
        e * h + f * j + m,
    )


def _to_rgb(values: list[float]) -> Color | None:
    """Convert 1, 3 or 4 colour components to RGB."""
    if len(values) == 1:
        return (values[0],) * 3
    if len(values) == 3:
        return values[0], values[1], values[2]
    if len(values) == 4:
        c, m, y, k = values
        return (1 - c) * (1 - k), (1 - m) * (1 - k), (1 - y) * (1 - k)
    return None


def _skip_string(data: bytes, pos: int) -> int:
    """Return the position after a literal string whose "(" is before ``pos``."""
    depth = 1
    while depth:
        match = _STRING_PART.search(data, pos)
        if match is None:
            return len(data)
        pos = match.end()
        if match[0] == b"(":
            depth += 1
        elif match[0] == b")":
            depth -= 1
    return pos


def _operations(data: bytes) -> Iterator[tuple[bytes, list[float], bytes | None]]:
    """Yield (operator, numeric operands, last name operand)."""
    pos = 0
    numbers: list[float] = []
    name: bytes | None = None
    while (match := _TOKEN.search(data, pos)) is not None:
        pos = match.end()
        kind = match.lastgroup
        if kind == "num":
            numbers.append(float(match[0]))
        elif kind == "name":
            name = match[0][1:]
        elif kind == "str":
            pos = _skip_string(data, pos)
        elif kind == "op":
            operator = match[0]
            if operator == b"ID":
                end = _INLINE_IMAGE_END.search(data, pos)
                pos = end.end() if end else len(data)
            yield operator, numbers, name
            numbers = []
            name = None


class _Interpreter:
    """Replay path construction and painting operators."""

    def __init__(self, height: float, x0: float) -> None:
        self.shapes: list[Shape] = []
        self._height = height
        self._x0 = x0

    def run(self, data: bytes, resources: Any, ctm: Matrix, depth: int = 0) -> None:
        """Interpret one content stream."""
        color: Color = (0.0, 0.0, 0.0)
        stack: list[tuple[Matrix, Color]] = []
        path: list[Contour] = []
        current: Contour = []
        last: Point = (0.0, 0.0)

        def transform(x: float, y: float) -> Point:
            return (
                ctm[0] * x + ctm[2] * y + ctm[4] - self._x0,
                self._height - (ctm[1] * x + ctm[3] * y + ctm[5]),
            )

        for operator, args, name in _operations(data):
            count = len(args)
            if operator == b"m" and count >= 2:
                last = (args[-2], args[-1])
                current = [transform(*last)]
                path.append(current)
            elif operator == b"l" and count >= 2:
                last = (args[-2], args[-1])
                current.append(transform(*last))
            elif operator in (b"c", b"v", b"y") and count >= 4:
                if operator == b"c" and count >= 6:
                    p1, p2, p3 = (args[0], args[1]), (args[2], args[3]), (args[4], args[5])
                elif operator == b"v":
                    p1, p2, p3 = last, (args[0], args[1]), (args[2], args[3])
                else:
                    p1, p2, p3 = (args[0], args[1]), (args[2], args[3]), (args[2], args[3])
                for t in _CURVE_STEPS:
                    s = 1 - t
                    k0, k1, k2, k3 = s * s * s, 3 * s * s * t, 3 * s * t * t, t * t * t
                    current.append(
                        transform(
                            k0 * last[0] + k1 * p1[0] + k2 * p2[0] + k3 * p3[0],
                            k0 * last[1] + k1 * p1[1] + k2 * p2[1] + k3 * p3[1],
                        )
                    )
                last = p3
            elif operator == b"re" and count >= 4:
                x, y, w, h = args[-4:]
                last = (x, y)
                path.append(
                    [
                        transform(x, y),
                        transform(x + w, y),
                        transform(x + w, y + h),
                        transform(x, y + h),
                    ]
                )
                current = path[-1]
            elif operator in (b"f", b"f*", b"F", b"B", b"B*", b"b", b"b*"):
                self._paint(path, color)
                path, current = [], []
            elif operator in (b"n", b"S", b"s"):
                path, current = [], []
            elif operator in (b"g", b"rg", b"k", b"sc", b"scn"):
                color = _to_rgb(args) or color
            elif operator == b"cs":
                color = (0.0, 0.0, 0.0)
            elif operator == b"q":
                stack.append((ctm, color))
            elif operator == b"Q":
                if stack:
                    ctm, color = stack.pop()
            elif operator == b"cm" and count >= 6:
                ctm = _multiply(tuple(args[-6:]), ctm)  # type: ignore[arg-type]
            elif operator == b"Do" and name and depth < _MAX_FORM_DEPTH:
                self._run_form(name, resources, ctm, depth)

    def _run_form(self, name: bytes, resources: Any, ctm: Matrix, depth: int) -> None:
        xobjects = (resources or {}).get("/XObject")
        if xobjects is None:
            return
        form = xobjects.get_object().get("/" + name.decode("latin-1"))
        if form is None:
            return
        form = form.get_object()
        if form.get("/Subtype") != "/Form":
            return
        matrix = tuple(float(value) for value in form.get("/Matrix", IDENTITY))
        inner = form.get("/Resources")
        self.run(
            form.get_data(),
            inner.get_object() if inner is not None else resources,
            _multiply(matrix, ctm),  # type: ignore[arg-type]
            depth + 1,
        )

    def _paint(self, path: list[Contour], color: Color) -> None:
        contours = [contour for contour in path if len(contour) > 2]
        if not contours:
            return
        boxes = [contour_bbox(contour) for contour in contours]
        self.shapes.append(
            Shape(
                contours,
                color,
                (
                    min(box[0] for box in boxes),
                    min(box[1] for box in boxes),
                    max(box[2] for box in boxes),
                    max(box[3] for box in boxes),
                ),
            )
        )


def page_shapes(page: Any) -> list[Shape]:
    """Return the filled shapes of a ``pypdf`` page in painting order."""
    contents = page.get_contents()
    if contents is None:
        return []
    box = page.mediabox
    interpreter = _Interpreter(float(box.top), float(box.left))
    resources = page.get("/Resources")
    interpreter.run(
        contents.get_data(),
        resources.get_object() if resources is not None else None,
        IDENTITY,
    )
    return interpreter.shapes
