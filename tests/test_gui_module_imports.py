import importlib
import unittest


class GuiModuleImportTests(unittest.TestCase):
    def test_optional_gui_modules_import_without_creating_qt_application(self):
        for module_name in (
            "fr24_collector.gui.map_html",
            "fr24_collector.gui.map_widget",
            "fr24_collector.gui.main_window",
            "fr24_collector.gui.app",
        ):
            with self.subTest(module=module_name):
                self.assertIsNotNone(importlib.import_module(module_name))


if __name__ == "__main__":
    unittest.main()
