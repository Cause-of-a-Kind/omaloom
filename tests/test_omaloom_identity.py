#!/usr/bin/env python3
"""The relisted plugin must not reuse its retired runtime identity."""
from pathlib import Path
import json
import unittest

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_ID = "coak.omaloom-recorder"


class RelistedIdentityTests(unittest.TestCase):
    def test_manifest_and_runtime_references_use_the_new_identity(self):
        manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["id"], PLUGIN_ID)
        for name in ("BarWidget.qml", "Panel.qml", "Service.qml", "OmaloomSettings.qml"):
            with self.subTest(component=name):
                source = (ROOT / "qml" / name).read_text(encoding="utf-8")
                self.assertNotIn('"coak.omaloom"', source)
                self.assertNotIn("/plugins/coak.omaloom/", source)
                self.assertIn("/plugins/" + PLUGIN_ID + "/bin/", source)
                if name != "OmaloomSettings.qml":
                    self.assertIn('moduleName: "' + PLUGIN_ID + '"', source)
        settings = (ROOT / "qml/OmaloomSettings.qml").read_text(encoding="utf-8")
        self.assertIn('settingsPath: home + "/.config/omaloom/settings.json"', settings)


if __name__ == "__main__":
    unittest.main()
