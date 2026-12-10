"""A Google Maps link for a place written as text: opens a search for it, no API key and nothing to set up."""
from __future__ import annotations

import urllib.parse

SEARCH_URL = "https://www.google.com/maps/search/?api=1&query="


def maps_url(place: str) -> str:
    """The Google Maps search for ``place`` ("" when there is no place). The Android app builds the same link."""
    place = " ".join(place.split())
    return SEARCH_URL + urllib.parse.quote(place, safe="") if place else ""
