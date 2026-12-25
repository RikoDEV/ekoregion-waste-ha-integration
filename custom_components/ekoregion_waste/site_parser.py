"""Read the municipality, locality and street lists of eko-region.pl.

Standard library only, so it can be tested without Home Assistant.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from html.parser import HTMLParser
import re
from urllib.parse import urljoin

RESIDENTIAL = "residential"
NON_RESIDENTIAL = "non_residential"

_MUNICIPALITY_URL = re.compile(r"/gmina/([^/]+)/?$")


@dataclass(slots=True)
class Place:
    """A locality or a street with its calendars."""

    name: str
    documents: dict[str, str] = field(default_factory=dict)  # property type -> PDF URL
    streets_url: str | None = None


class _LinkParser(HTMLParser):
    """Collect the municipalities linked from the schedule page."""

    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.municipalities: dict[str, tuple[str, str]] = {}
        self._base_url = base_url
        self._href: str | None = None
        self._text = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "a":
            self._href = dict(attrs).get("href")
            self._text = ""

    def handle_data(self, data: str) -> None:
        self._text += data

    def handle_endtag(self, tag: str) -> None:
        if tag != "a" or self._href is None:
            return
        url = urljoin(self._base_url, self._href)
        match = _MUNICIPALITY_URL.search(url)
        name = " ".join(self._text.split())
        if match and name:
            self.municipalities[match[1]] = (name, url)
        self._href = None


class _PlaceParser(HTMLParser):
    """Collect the ``city_single`` and ``street_single`` blocks."""

    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.places: list[Place] = []
        self._base_url = base_url
        self._capture: str | None = None
        self._href: str | None = None
        self._classes: list[str] = []
        self._text = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        classes = (values.get("class") or "").split()
        if tag == "div" and {"city_single", "street_single"} & set(classes):
            self.places.append(Place(""))
        elif not self.places:
            return
        elif tag == "strong" and not self.places[-1].name:
            self._capture, self._text = "name", ""
        elif tag == "a" and "button" in classes:
            self._capture, self._text = "link", ""
            self._href, self._classes = values.get("href"), classes

    def handle_data(self, data: str) -> None:
        if self._capture:
            self._text += data

    def handle_endtag(self, tag: str) -> None:
        text = " ".join(self._text.split())
        if self._capture == "name" and tag == "strong":
            self.places[-1].name = text
        elif self._capture == "link" and tag == "a":
            self._add_link(text)
        else:
            return
        self._capture = None

    def _add_link(self, text: str) -> None:
        if not self._href or self._href == "#" or "disabled" in self._classes:
            return
        url = urljoin(self._base_url, self._href)
        place = self.places[-1]
        if "see-streets" in self._classes:
            place.streets_url = url
        elif "see-file" in self._classes:
            kind = NON_RESIDENTIAL if "niezamieszk" in text.lower() else RESIDENTIAL
            place.documents.setdefault(kind, url)


def parse_municipalities(html: str, base_url: str) -> dict[str, tuple[str, str]]:
    """Return ``{slug: (name, url)}`` of the served municipalities."""
    parser = _LinkParser(base_url)
    parser.feed(html)
    return parser.municipalities


def parse_places(html: str, base_url: str) -> list[Place]:
    """Return the localities or streets that have any calendar."""
    parser = _PlaceParser(base_url)
    parser.feed(html)
    return [
        place for place in parser.places if place.name and (place.documents or place.streets_url)
    ]
