import unittest

from fr24_collector.gui.map_html import (
    DEFAULT_ATTRIBUTION, DEFAULT_TILE_URL, MapConfigurationError,
    build_map_html, validate_tile_url,
)


class MapHtmlTests(unittest.TestCase):
    def test_default_online_map_uses_https_tiles_and_visible_attribution(self):
        html = build_map_html()
        self.assertIn(DEFAULT_TILE_URL, html)
        self.assertIn("OpenStreetMap contributors", html)
        self.assertIn("L.tileLayer", html)
        self.assertIn("updateFlights: function", html)
        self.assertIn("const visibleIds = new Set()", html)
        self.assertIn("if (!visibleIds.has(id))", html)
        self.assertIn("setTrack: function", html)
        self.assertIn("centerOnCoordinates: function", html)
        self.assertIn("const catalogIndex = Number(airport._catalog_index)", html)
        self.assertIn("window.fr24Bridge.selectAirport(catalogIndex)", html)
        self.assertIn("window.fr24Bridge.mapReady()", html)
        self.assertIn("updateView(center.lat, center.lng, map.getZoom())", html)

    def test_aircraft_are_heading_oriented_icons_with_permanent_data_cards(self):
        html = build_map_html()
        self.assertIn("function flightIcon(track, selected)", html)
        self.assertIn("rotate(' + heading + 'deg)", html)
        self.assertIn('fill="#F8C024"', html)
        self.assertIn('stroke="#b07bff"', html)
        self.assertIn("marker.on('click', () => { selectFlight(id, marker._fr24Flight); marker.openTooltip(); });", html)
        self.assertIn("function flightCard(flight)", html)
        self.assertIn("marker._fr24Flight = flight", html)
        self.assertIn("function sendFlightSelection(selection)", html)
        self.assertIn("pendingFlightSelection = selection", html)
        self.assertIn("if (pendingFlightSelection) sendFlightSelection(pendingFlightSelection)", html)
        self.assertIn("function initializeBridge(attempt)", html)
        self.assertIn("window.fr24Bridge.mapReady()", html)
        self.assertIn("typeof qt !== 'undefined' && qt.webChannelTransport", html)
        self.assertIn("window.setTimeout(() => initializeBridge(attempt + 1), 100)", html)
        self.assertIn(".plane-marker.selected::after", html)
        self.assertIn("permanent:false", html)
        self.assertIn("sticky:true", html)
        self.assertIn("marker.openTooltip()", html)
        self.assertIn("fields.origin", html)
        self.assertIn("fields.destination", html)
        self.assertIn("fields.speed", html)
        self.assertIn("fields.altitude", html)

    def test_custom_provider_url_is_supported(self):
        url = "https://tiles.example.net/{z}/{x}/{y}.png"
        self.assertEqual(validate_tile_url(url), url)
        html = build_map_html(tile_url=url, attribution="Example tiles")
        self.assertIn(url, html)
        self.assertIn("Example tiles", html)

    def test_http_or_incomplete_tile_url_is_rejected(self):
        with self.assertRaises(MapConfigurationError):
            validate_tile_url("http://tiles.example/{z}/{x}/{y}.png")
        with self.assertRaises(MapConfigurationError):
            validate_tile_url("https://tiles.example/{z}/{x}.png")

    def test_map_center_zoom_and_attribution_are_validated(self):
        with self.assertRaises(MapConfigurationError):
            build_map_html(center=(100, 0))
        with self.assertRaises(MapConfigurationError):
            build_map_html(zoom=0)
        with self.assertRaises(MapConfigurationError):
            build_map_html(attribution="")

    def test_tile_url_cannot_close_script_element(self):
        url = "https://tiles.example/{z}/{x}/{y}.png?x=</script><script>alert(1)</script>"
        html = build_map_html(tile_url=url)
        self.assertNotIn("</script><script>alert(1)", html)
        self.assertIn("<\\/script>", html)


if __name__ == "__main__":
    unittest.main()
