import sys
import unittest
from unittest.mock import patch

from fr24_collector.gui import app


class GuiEntrypointTests(unittest.TestCase):
    def test_main_passes_smoke_test_and_settings_arguments(self):
        with patch("fr24_collector.gui.app.run_gui", return_value=0) as run_gui:
            result = app.main([
                "--settings", "C:/temp/fr24/settings.json",
                "--smoke-test-seconds", "7",
            ])
        self.assertEqual(result, 0)
        run_gui.assert_called_once_with(
            settings_path="C:/temp/fr24/settings.json",
            smoke_test_seconds=7,
            argv=[sys.argv[0]],
        )

    def test_main_defaults_to_normal_gui_launch(self):
        with patch("fr24_collector.gui.app.run_gui", return_value=0) as run_gui:
            result = app.main([])
        self.assertEqual(result, 0)
        run_gui.assert_called_once_with(
            settings_path=None,
            smoke_test_seconds=None,
            argv=[sys.argv[0]],
        )


if __name__ == "__main__":
    unittest.main()
