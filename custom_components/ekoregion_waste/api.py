"""Async client for the public pages and PDF calendars of eko-region.pl."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from time import monotonic

import aiohttp

from .const import BASE_URL, SCHEDULE_PATH
from .site_parser import Place, parse_municipalities, parse_places

_TIMEOUT = 60
_PAGE_CACHE_SECONDS = 600
_MAX_PDF_SIZE = 30 * 1024 * 1024


class EkoRegionError(Exception):
    """Base error of the client."""


class EkoRegionConnectionError(EkoRegionError):
    """The website could not be reached."""


class EkoRegionNotFoundError(EkoRegionError):
    """The location or its calendar is no longer on the website."""


@dataclass(frozen=True, slots=True)
class Document:
    """A downloaded PDF with its cache validators."""

    url: str
    content: bytes
    etag: str | None
    last_modified: str | None


class EkoRegionClient:
    """Fetch pages one after another, to stay gentle to the server."""

    def __init__(self, session: aiohttp.ClientSession) -> None:
        """Initialize the client."""
        self._session = session
        self._lock = asyncio.Lock()
        self._pages: dict[str, tuple[float, str]] = {}

    async def _async_get_page(self, url: str) -> str:
        """Return a page; locations of one municipality share the download."""
        async with self._lock:
            cached = self._pages.get(url)
            if cached is not None and monotonic() - cached[0] < _PAGE_CACHE_SECONDS:
                return cached[1]
            try:
                async with (
                    asyncio.timeout(_TIMEOUT),
                    self._session.get(url) as response,
                ):
                    if response.status in (404, 410):
                        raise EkoRegionNotFoundError(f"{url} does not exist")
                    response.raise_for_status()
                    text = await response.text(errors="replace")
            except (aiohttp.ClientError, TimeoutError) as err:
                raise EkoRegionConnectionError(f"Cannot fetch {url}: {err}") from err
            self._pages[url] = (monotonic(), text)
            return text

    async def async_get_municipalities(self) -> dict[str, tuple[str, str]]:
        """Return ``{slug: (name, url)}``."""
        url = f"{BASE_URL}{SCHEDULE_PATH}"
        municipalities = parse_municipalities(await self._async_get_page(url), url)
        if not municipalities:
            raise EkoRegionConnectionError("The website lists no municipalities")
        return municipalities

    async def async_get_places(self, url: str) -> list[Place]:
        """Return the localities of a municipality or the streets of a locality."""
        return parse_places(await self._async_get_page(url), url)

    async def async_find_document(
        self, municipality: str, locality: str, street: str | None, property_type: str
    ) -> str:
        """Return the current PDF address of a location."""
        municipalities = await self.async_get_municipalities()
        if municipality not in municipalities:
            raise EkoRegionNotFoundError(f"Municipality {municipality} is not listed")
        place = _find(await self.async_get_places(municipalities[municipality][1]), locality)
        if street is not None:
            if place.streets_url is None:
                raise EkoRegionNotFoundError(f"{locality} has no list of streets")
            place = _find(await self.async_get_places(place.streets_url), street)
        if property_type not in place.documents:
            raise EkoRegionNotFoundError(f"{place.name} has no calendar")
        return place.documents[property_type]

    async def async_get_document(
        self, url: str, etag: str | None = None, last_modified: str | None = None
    ) -> Document | None:
        """Download a PDF, or return ``None`` when it has not changed."""
        headers = {}
        if etag:
            headers["If-None-Match"] = etag
        if last_modified:
            headers["If-Modified-Since"] = last_modified
        async with self._lock:
            try:
                async with (
                    asyncio.timeout(_TIMEOUT),
                    self._session.get(url, headers=headers) as response,
                ):
                    if response.status == 304:
                        return None
                    if response.status in (404, 410):
                        raise EkoRegionNotFoundError(f"{url} does not exist")
                    response.raise_for_status()
                    if int(response.headers.get("Content-Length", 0)) > _MAX_PDF_SIZE:
                        raise EkoRegionConnectionError(f"{url} is too large")
                    return Document(
                        url,
                        await response.read(),
                        response.headers.get("ETag"),
                        response.headers.get("Last-Modified"),
                    )
            except (aiohttp.ClientError, TimeoutError) as err:
                raise EkoRegionConnectionError(f"Cannot fetch {url}: {err}") from err


def _find(places: list[Place], name: str) -> Place:
    wanted = name.casefold()
    for place in places:
        if place.name.casefold() == wanted:
            return place
    raise EkoRegionNotFoundError(f"{name} is not listed")
