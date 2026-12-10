"""The "Map" button by the location: a plain Google Maps search link, no API key."""
from core.services.maps import maps_url


def test_maps_link():
    assert maps_url("台北 101") == "https://www.google.com/maps/search/?api=1&query=%E5%8F%B0%E5%8C%97%20101"
    assert maps_url("  Room 302,\n  Taipei & Co ") == \
        "https://www.google.com/maps/search/?api=1&query=Room%20302%2C%20Taipei%20%26%20Co"
    assert maps_url("  ") == ""
