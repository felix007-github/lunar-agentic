import unittest
from pathlib import Path

from rsi_memory.core.paths import PACKAGE_ROOT, SERVICE_ROOT


class PathTests(unittest.TestCase):
    def test_configuration_and_data_stay_at_service_root(self):
        expected = Path(__file__).resolve().parents[1]
        self.assertEqual(SERVICE_ROOT, expected)
        self.assertEqual(PACKAGE_ROOT, expected / "src" / "rsi_memory")
