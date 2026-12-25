"""Constants for the Eko-Region Waste Calendar integration."""

from __future__ import annotations

from datetime import timedelta

DOMAIN = "ekoregion_waste"

BASE_URL = "https://eko-region.pl"
SCHEDULE_PATH = "/harmonogram-odbioru-odpadow/"

CONF_MUNICIPALITY = "municipality"
CONF_MUNICIPALITY_NAME = "municipality_name"
CONF_LOCALITY = "locality"
CONF_STREET = "street"
CONF_PROPERTY_TYPE = "property_type"
CONF_VARIANT = "variant"
CONF_PAGE = "page"
CONF_SCAN_INTERVAL = "scan_interval"

DEFAULT_SCAN_INTERVAL = 12  # hours
RETRY_INTERVAL = timedelta(minutes=30)

SUBENTRY_LOCATION = "location"

STORAGE_VERSION = 1

MANUFACTURER = "EKO-REGION Sp. z o.o."
MODEL = "Harmonogram odbioru odpadów"
