"""The contract maintenance command works without an installed AI service."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from runpy import run_path

SCRIPT = Path(__file__).resolve().parents[1] / "sync_public_contracts.py"
SYNC = run_path(str(SCRIPT))


class ContractSyncTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.working_directory = self.root / "unrelated-working-directory"
        self.working_directory.mkdir()

    def fixture(self, layout):
        project = self.root / layout
        service = project / "services/lunar-ai" if layout == "repository" else project
        (service / "src/lunar_ai").mkdir(parents=True)
        canonical = project / "contracts/lunar-ai-edit-v1"
        (canonical / "schemas").mkdir(parents=True)
        (canonical / "contract.json").write_text("{}", encoding="utf-8")
        for name in SYNC["PUBLIC_SCHEMAS"]:
            (canonical / "schemas" / f"{name}.json").write_text(
                json.dumps({"title": name, "const": "canonical source"}),
                encoding="utf-8",
            )
        command = project / "scripts/sync_public_contracts.py"
        command.parent.mkdir()
        shutil.copyfile(SCRIPT, command)
        return service, canonical, command

    def test_contract_root_supports_repository_and_standalone_sources(self):
        for layout in ("repository", "standalone"):
            with self.subTest(layout=layout):
                service, canonical, _ = self.fixture(layout)
                self.assertEqual(SYNC["contract_root"](service), canonical.resolve())

    def test_check_preserves_drift_and_sync_repairs_only_bundled_schemas(self):
        service, canonical, _ = self.fixture("standalone")
        target = service / "src/lunar_ai/schemas/studio/contracts"
        with self.assertRaisesRegex(ValueError, "Stale bundled contracts"):
            SYNC["sync_contracts"](service, check=True)
        self.assertFalse(target.exists())
        SYNC["sync_contracts"](service)
        changed = target / "proposal.json"
        missing = target / "exchange.json"
        changed.write_bytes(b"stale content")
        missing.unlink()
        unrelated = target / "preserve.txt"
        unrelated.write_text("unrelated file", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, r"proposal\.json, exchange\.json"):
            SYNC["sync_contracts"](service, check=True)
        self.assertEqual(changed.read_bytes(), b"stale content")
        self.assertFalse(missing.exists())
        SYNC["sync_contracts"](service)
        SYNC["sync_contracts"](service, check=True)
        for name in SYNC["PUBLIC_SCHEMAS"]:
            filename = f"{name}.json"
            self.assertEqual(
                (target / filename).read_bytes(),
                (canonical / "schemas" / filename).read_bytes(),
            )
        self.assertEqual(unrelated.read_text(encoding="utf-8"), "unrelated file")

    def assert_cli_works(self, layout):
        service, canonical, command = self.fixture(layout)
        target = service / "src/lunar_ai/schemas/studio/contracts"

        def run(*arguments):
            return subprocess.run(
                [sys.executable, "-I", "-S", "-B", str(command), *arguments],
                cwd=self.working_directory,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=30,
                check=False,
            )

        help_result = run("--help")
        self.assertEqual(help_result.returncode, 0, help_result.stderr)
        self.assertIn("--check", help_result.stdout)
        self.assertFalse(target.exists())
        stale = run("--check")
        self.assertNotEqual(stale.returncode, 0)
        self.assertIn("Stale bundled contracts", stale.stderr)
        self.assertFalse(target.exists())
        repaired = run()
        self.assertEqual(repaired.returncode, 0, repaired.stderr)
        checked = run("--check")
        self.assertEqual(checked.returncode, 0, checked.stderr)
        self.assertIn("Public AI contracts are in sync.", checked.stdout)
        self.assertEqual(
            (target / "proposal.json").read_bytes(),
            (canonical / "schemas/proposal.json").read_bytes(),
        )
        self.assertEqual(list(self.working_directory.iterdir()), [])

    def test_cli_locates_repository_service_from_another_working_directory(self):
        self.assert_cli_works("repository")

    def test_cli_locates_standalone_service_from_another_working_directory(self):
        self.assert_cli_works("standalone")


if __name__ == "__main__":
    unittest.main()
