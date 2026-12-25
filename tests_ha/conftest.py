"""Fixtures: a fake eko-region.pl serving the documents in tests/fixtures."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures"
BASE = "https://eko-region.pl"
PDF = f"{BASE}/wp-content/uploads/2025/10/Makow_36.pdf"


class FakeSite:
    """The website; attributes can be changed between updates."""

    def __init__(self, mocker: AiohttpClientMocker) -> None:
        self.mocker = mocker
        self.online = True
        self.pdf = "makow_36.pdf"
        self.modified = True
        self.locality_html = (FIXTURES / "gmina_makow.html").read_text(encoding="utf-8")
        self.publish()

    def publish(self) -> None:
        """Register the responses for the current state."""
        self.mocker.clear_requests()
        if not self.online:
            for url in ("/harmonogram-odbioru-odpadow/", "/gmina/makow/"):
                self.mocker.get(f"{BASE}{url}", exc=TimeoutError())
            self.mocker.get(PDF, exc=TimeoutError())
            return
        self.mocker.get(
            f"{BASE}/harmonogram-odbioru-odpadow/",
            text=(FIXTURES / "harmonogram.html").read_text(encoding="utf-8"),
        )
        self.mocker.get(f"{BASE}/gmina/makow/", text=self.locality_html)
        self.mocker.get(
            f"{BASE}/miasto/makow/",
            text=(FIXTURES / "miasto_makow.html").read_text(encoding="utf-8"),
        )
        for number in ("33", "34", "35", "36", "37"):
            url = f"{BASE}/wp-content/uploads/2025/10/Makow_{number}.pdf"
            if self.modified:
                self.mocker.get(
                    url,
                    content=(FIXTURES / self.pdf).read_bytes(),
                    headers={"ETag": f'"{self.pdf}"'},
                )
            else:
                self.mocker.get(url, status=304)


@pytest.fixture(autouse=True)
def _enable_custom_integrations(enable_custom_integrations):
    """Load the integration from custom_components."""


@pytest.fixture(autouse=True)
def _no_page_cache():
    """Every update reads the pages again."""
    with patch("custom_components.ekoregion_waste.api._PAGE_CACHE_SECONDS", -1):
        yield


@pytest.fixture
def site(aioclient_mock: AiohttpClientMocker) -> FakeSite:
    """Return the fake website."""
    return FakeSite(aioclient_mock)
