#!/usr/bin/env python3
"""Guard the Qt 6.12 QtQuick.Color / Commons.Color namespace collision."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]


class QtColorCompatibilityTests(unittest.TestCase):
    def test_commons_colors_are_explicitly_qualified(self):
        failures = []
        for path in sorted((ROOT / "qml").glob("*.qml")):
            source = path.read_text(encoding="utf-8")
            for number, line in enumerate(source.splitlines(), 1):
                if re.search(r"(?<![\w.])Color\s*\.", line):
                    failures.append(f"{path.name}:{number}: {line.strip()}")
            if "Commons.Color." in source:
                self.assertRegex(source, r"(?m)^import qs\.Commons as Commons$")
        self.assertEqual(failures, [], "QtQuick.Color shadows unqualified Commons.Color:\n" + "\n".join(failures))


if __name__ == "__main__":
    unittest.main()
