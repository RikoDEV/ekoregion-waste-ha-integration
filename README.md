<div align="center">

<img src="custom_components/ekoregion_waste/brand/logo@2x.png" alt="Eko-Region Waste Calendar" width="360" />

# Eko-Region Waste Calendar

**An unofficial integration: waste collection dates from eko-region.pl as a Home Assistant calendar that keeps itself up to date.**

Choose your municipality, locality and street. The integration finds the PDF calendar, reads the
dates from it and checks for changes on its own.

[![Validate](https://github.com/RikoDEV/ekoregion-waste-ha-integration/actions/workflows/validate.yaml/badge.svg)](https://github.com/RikoDEV/ekoregion-waste-ha-integration/actions/workflows/validate.yaml)
[![HACS: Custom](https://img.shields.io/badge/HACS-Custom-orange.svg)](https://hacs.xyz)
[![Home Assistant: 2026.3+](https://img.shields.io/badge/Home%20Assistant-2026.3%2B-blue.svg)](https://www.home-assistant.io)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

[![Open your Home Assistant instance and open this repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=RikoDEV&repository=ekoregion-waste-ha-integration&category=integration)

[Quick start](#quick-start) · [Entities](#entities) · [Reminder](#evening-reminder) · [How it works](#how-it-works) · [Polski](README_pl.md)

</div>

---

## Features

- **Any number of locations.** Each one is a *subentry* of the integration with its own device and
  calendar. All municipalities listed on eko-region.pl can be chosen, apart from Pabianice
  (town), for which the website has no calendars
- **Automatic updates.** The website is checked every 12 hours (configurable). An unchanged PDF is
  not downloaded again
- **Keeps the current year.** Eko-Region replaces the PDF with next year's calendar in autumn, under
  the same address. Every year that was read is stored, so December does not vanish
- **Works offline.** Known dates stay available when the website is down
- **Understands the details**: moved days such as `7(czw)`, ash collected instead of bio or together
  with mixed waste, bulky waste dates, and PDFs with several calendars for different frequencies
- **Tells you when something is wrong** in *Settings → Repairs*, and never guesses a date it cannot read
- English and Polish

## Quick start

1. Click the button at the top of this page, then **Download** in HACS. If HACS answers "Repository
   not found", open its menu (⋮) → **Custom repositories** and add
   `https://github.com/RikoDEV/ekoregion-waste-ha-integration` as an **Integration**.
   To install by hand, copy `custom_components/ekoregion_waste` to `config/custom_components/`.
2. Restart Home Assistant.
3. Press the button below, or go to **Settings** → **Devices & services** → **Add integration** → **Eko-Region Waste
   Calendar** and choose your location.
4. For more locations press **Add location** on the integration page. The menu beside a location
   changes or deletes it.

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=ekoregion_waste)

## Entities

| Entity | Meaning |
| --- | --- |
| Calendar *Waste collection* | One all-day event per waste type |
| *Next pickup*, *Next pickup waste*, *Days to pickup* | The next collection day and what is collected |
| *Metals and plastics*, *Paper*, *Glass*, *Bio*, *Mixed waste*, *Ash*, *Bulky waste* | Next date of each type; only types in your calendar are created |
| *Pickup today*, *Pickup tomorrow* | On when there is a collection; attributes `waste_types` and `waste_names` |
| Event *Schedule change* | `new_year` or `updated`, with the `added` and `removed` dates |
| *Schedule valid until*, *Last check*, button *Check for changes* | Diagnostics |

Bulky waste is sometimes announced as a period ("6 - 14 May", a different village every day). It is
shown in the calendar and its own sensor, but does not switch on *Pickup tomorrow*.

## Evening reminder

The blueprint sends one message listing everything collected the next day:

[![Import the blueprint.](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FRikoDEV%2Fekoregion-waste-ha-integration%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fekoregion_waste%2Freminder.yaml)

## How it works

The website links one PDF per locality or street. Its table is mostly converted to curves, so the
dates are not text and no text extractor can see them. The integration replays the drawing
operators of the page, finds the grid and the coloured columns, and compares each outline with
bitmaps of the digits. An outline that matches nothing well enough is reported, not guessed.

The parser was run on all 626 PDFs published in December 2026 (789 calendar pages, about 49,000
dates). All pages could be read. One date had a weekday that does not match it, which is a misprint in the
document.

Limits:

- Bulky waste notes that are drawn as curves (for example in Galewice) are not read
- If Eko-Region changes the layout, the last known dates stay and a repair issue appears

## Repository layout

| Part | Location |
| --- | --- |
| Integration | [`custom_components/ekoregion_waste/`](custom_components/ekoregion_waste) |
| PDF drawing interpreter, character matching, table parser | [`pdf_vector.py`](custom_components/ekoregion_waste/pdf_vector.py), [`glyphs.py`](custom_components/ekoregion_waste/glyphs.py), [`schedule_parser.py`](custom_components/ekoregion_waste/schedule_parser.py) |
| Generators for the digit bitmaps and the logo | [`scripts/`](scripts) |
| Parser tests, with real documents | [`tests/`](tests) |
| Tests inside Home Assistant | [`tests_ha/`](tests_ha) |

```sh
pip install pypdf
python -m unittest discover -s tests -v

pip install pytest-homeassistant-custom-component   # Linux or WSL
python -m pytest tests_ha
```

## Disclaimer

This is an unofficial, community project, not affiliated with EKO-REGION Sp. z o.o. The calendars
belong to their owner, and the official document is always decisive. The logo in `brand/` is original
artwork.

## License

[MIT](LICENSE), for the code only.
