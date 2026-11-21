import unittest
from pathlib import Path

from lunar_api.loop.core.paths import PACKAGE_ROOT, SERVICE_ROOT


class PathTests(unittest.TestCase):
    def test_configuration_and_data_stay_at_service_root(self):
        expected = Path(__file__).resolve().parents[2]
        self.assertEqual(SERVICE_ROOT, expected)
        self.assertEqual(PACKAGE_ROOT, expected / "src" / "lunar_api" / "loop")
