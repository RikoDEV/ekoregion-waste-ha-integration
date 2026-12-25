"""Tests for the PDF and HTML parsers (no Home Assistant needed).

    pip install pypdf
    python -m unittest discover -s tests -v

The fixtures are real documents; only the embedded font files were removed.
The expected dates were read from the rendered pages by eye.
"""

from __future__ import annotations

from datetime import date
import importlib
from pathlib import Path
import sys
import types
import unittest

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).resolve().parent / "fixtures"

# Register the package without running its __init__, which imports Home Assistant.
_package = types.ModuleType("eko_parsers")
_package.__path__ = [str(ROOT / "custom_components" / "ekoregion_waste")]
sys.modules["eko_parsers"] = _package
schedule_parser = importlib.import_module("eko_parsers.schedule_parser")
site_parser = importlib.import_module("eko_parsers.site_parser")


def load(name: str):
    return schedule_parser.parse_pdf((FIXTURES / f"{name}.pdf").read_bytes())


def days(schedule, waste: str, month: int) -> list[int]:
    return [p.start.day for p in schedule.pickups if p.waste == waste and p.start.month == month]


class ScheduleTest(unittest.TestCase):
    def assert_year(self, schedule, waste: str, expected: dict[int, list[int]]) -> None:
        self.assertEqual(
            {m: days(schedule, waste, m) for m in range(1, 13) if days(schedule, waste, m)},
            expected,
        )

    def test_whole_calendar(self) -> None:
        (schedule,) = load("makow_36")
        self.assertEqual(schedule.year, 2027)
        self.assertEqual(schedule.route, "36")
        self.assertEqual(schedule.warnings, [])
        self.assertEqual(schedule.wastes, ["metals_plastics", "paper", "glass", "bio", "mixed"])
        self.assert_year(
            schedule,
            "metals_plastics",
            {1: [18], 2: [15], 3: [15], 4: [12], 5: [10], 6: [7], 7: [5], 8: [2, 30],
             9: [27], 10: [25], 11: [22], 12: [20]},
        )  # fmt: skip
        self.assert_year(schedule, "paper", {1: [18], 4: [12], 7: [19], 10: [11]})
        self.assert_year(schedule, "glass", {3: [25], 6: [24], 9: [23], 12: [29]})
        self.assert_year(
            schedule,
            "bio",
            {1: [11], 2: [8], 3: [8], 4: [5, 19], 5: [4, 17, 31], 6: [14, 28], 7: [12, 26],
             8: [9, 23], 9: [6, 20], 10: [4, 18], 11: [15], 12: [13]},
        )  # fmt: skip
        self.assert_year(
            schedule,
            "mixed",
            {1: [21], 2: [18], 3: [18], 4: [1, 15, 29], 5: [13, 28], 6: [10, 24], 7: [8, 22],
             8: [5, 19], 9: [2, 16, 30], 10: [14, 28], 11: [25], 12: [23]},
        )  # fmt: skip

    def test_moved_days(self) -> None:
        (schedule,) = load("makow_36")
        moved = [(p.start, p.waste) for p in schedule.pickups if p.moved]
        self.assertEqual(
            moved,
            [
                (date(2027, 5, 4), "bio"),
                (date(2027, 5, 28), "mixed"),
                (date(2027, 12, 29), "glass"),
            ],
        )

    def test_narrow_ones_are_one_number(self) -> None:
        # "11" set in Arial used to be read as "1" and "1"
        schedule = load("szczercow_38ab")[0]
        self.assertEqual(days(schedule, "mixed", 8), [11])

    def test_split_cell_and_ash_instead_of_bio(self) -> None:
        schedule = load("szczercow_38ab")[0]
        self.assertEqual(days(schedule, "ash", 4), [9])
        self.assertEqual(days(schedule, "bio", 4), [23])
        self.assertEqual(days(schedule, "bio", 1), [])
        self.assertEqual(days(schedule, "ash", 1), [2])

    def test_stretched_digits_and_bulky_period(self) -> None:
        (schedule,) = load("szczercow_39")
        self.assertEqual(days(schedule, "bio", 8), [3, 17, 31])
        self.assertEqual(days(schedule, "metals_plastics", 9), [21])
        bulky = [(p.start, p.end) for p in schedule.pickups if p.waste == "bulky"]
        self.assertEqual(
            bulky,
            [
                (date(2027, 5, 6), date(2027, 5, 14)),
                (date(2027, 10, 18), date(2027, 10, 26)),
            ],
        )

    def test_ash_in_addition_to_mixed(self) -> None:
        (schedule,) = load("kleszczow_1")
        self.assertEqual(days(schedule, "mixed", 1), [5])
        self.assertEqual(days(schedule, "ash", 1), [5])
        self.assertEqual(days(schedule, "ash", 4), [])

    def test_title_converted_to_curves(self) -> None:
        (schedule,) = load("galewice_10")
        self.assertEqual(schedule.year, 2027)
        self.assertEqual(days(schedule, "mixed", 6), [1, 15, 29])
        self.assertEqual(days(schedule, "paper", 12), [27])

    def test_table_with_real_text(self) -> None:
        (schedule,) = load("pajeczno_gmina_30")
        self.assertEqual(days(schedule, "ash", 1), [25])
        self.assertEqual(days(schedule, "bio", 4), [12, 26])
        self.assertEqual(days(schedule, "metals_plastics", 5), [31])

    def test_long_weekday_names_and_bulky_dates(self) -> None:
        (schedule,) = load("brzeziny_miasto_4")
        self.assertEqual(days(schedule, "bio", 1), [7, 20])
        self.assertEqual(days(schedule, "glass", 3), [1, 30])
        self.assertEqual(days(schedule, "mixed", 12), [9, 22])
        bulky = [p.start for p in schedule.pickups if p.waste == "bulky"]
        self.assertEqual(bulky, [date(2027, 4, 20), date(2027, 9, 21)])

    def test_several_calendars_in_one_document(self) -> None:
        schedules = load("belchatow_miasto_53a_b_c_e_9x")
        self.assertEqual([s.route for s in schedules], ["53a", "53b", "53c", "53e", "53(9x)"])
        self.assertEqual({s.year for s in schedules}, {2026})
        self.assertEqual(days(schedules[0], "mixed", 1), [2])
        self.assertIn("komunalne 1/mies.", schedules[0].detail)

    def test_garbage(self) -> None:
        for data in (b"", b"<html></html>", b"%PDF-1.7\n"):
            with self.assertRaises(schedule_parser.ScheduleParseError):
                schedule_parser.parse_pdf(data)


class SiteTest(unittest.TestCase):
    BASE = "https://eko-region.pl/"

    def html(self, name: str) -> str:
        return (FIXTURES / name).read_text(encoding="utf-8")

    def test_municipalities(self) -> None:
        result = site_parser.parse_municipalities(self.html("harmonogram.html"), self.BASE)
        self.assertEqual(len(result), 54)
        self.assertEqual(result["makow"], ("Maków", "https://eko-region.pl/gmina/makow/"))

    def test_localities(self) -> None:
        places = {
            p.name: p for p in site_parser.parse_places(self.html("gmina_makow.html"), self.BASE)
        }
        self.assertEqual(
            places["Sielce Lewe"].documents,
            {"residential": "https://eko-region.pl/wp-content/uploads/2025/10/Makow_36.pdf"},
        )
        self.assertEqual(places["Maków"].streets_url, "https://eko-region.pl/miasto/makow/")
        self.assertEqual(places["Maków"].documents, {})

    def test_streets(self) -> None:
        places = site_parser.parse_places(self.html("miasto_makow.html"), self.BASE)
        self.assertEqual(places[0].name, "ul. Akacjowa")
        self.assertTrue(all(place.documents for place in places))


if __name__ == "__main__":
    unittest.main()
