"""Real QtWebEngine -> Leaflet marker -> QWebChannel integration test."""
from __future__ import annotations

import json
import os
import time
import unittest

os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu")

try:
    from PySide6.QtWidgets import QApplication
    from PySide6.QtTest import QTest
    from fr24_collector.gui.map_widget import MapWidget
except ImportError:  # pragma: no cover - optional GUI dependencies
    QApplication = None
    QTest = None
    MapWidget = None


@unittest.skipUnless(
    os.environ.get("FR24_RUN_WEBENGINE_TESTS") == "1" and MapWidget is not None,
    "QtWebEngine integration test is enabled in the Windows GUI workflow",
)
class MapWidgetMarkerClickIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def wait_until(self, predicate, timeout_seconds=35):
        deadline = time.monotonic() + timeout_seconds
        while time.monotonic() < deadline:
            self.app.processEvents()
            if predicate():
                return True
            QTest.qWait(25)
        self.app.processEvents()
        return bool(predicate())

    def test_real_leaflet_marker_click_reaches_python_bridge_with_flight_payload(self):
        widget = MapWidget(center=(40.0, 50.0), zoom=5)
        selected = []
        ready = []
        widget.flightSelected.connect(lambda fr24_id, payload: selected.append((fr24_id, payload)))
        widget.mapReady.connect(lambda: ready.append(True))
        widget.resize(900, 650)
        widget.show()
        self.addCleanup(widget.close)

        if not self.wait_until(lambda: bool(ready)):
            diagnostics = []
            widget.view.page().runJavaScript(
                "JSON.stringify({leaflet:typeof window.L, qwebchannel:typeof window.QWebChannel, "
                "qt:typeof window.qt, map:typeof window.fr24Map, ready:document.readyState, "
                "error:document.getElementById('map-error')?.textContent})",
                lambda value: diagnostics.append(value),
            )
            self.wait_until(lambda: bool(diagnostics), timeout_seconds=3)
            self.fail(
                "Leaflet/QWebChannel did not report map readiness; browser state: "
                + (diagnostics[0] if diagnostics else "JavaScript diagnostic unavailable")
            )

        flight = {
            "fr24_id": "e2e123",
            "latitude": 40.0,
            "longitude": 50.0,
            "callsign": "TEST123",
            "icao24": "4CA123",
            "altitude": 12000,
            "speed": 310,
        }
        widget.update_flights([flight])
        click_result = []
        widget.view.page().runJavaScript(
            "window.fr24Map.fireFlightMarkerClick('e2e123')",
            lambda result: click_result.append(result),
        )

        self.assertTrue(
            self.wait_until(lambda: bool(click_result)),
            "JavaScript marker click command did not complete",
        )
        self.assertTrue(click_result[0], "Leaflet marker was not created")
        self.assertTrue(
            self.wait_until(lambda: bool(selected)),
            "Leaflet marker click did not reach Python flightSelected signal",
        )
        fr24_id, payload_json = selected[0]
        self.assertEqual(fr24_id, "e2e123")
        self.assertEqual(json.loads(payload_json)["callsign"], "TEST123")
        self.assertEqual(json.loads(payload_json)["icao24"], "4CA123")


if __name__ == "__main__":
    unittest.main()
