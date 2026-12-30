"""The cleanup command respects explicit targets and reports failed work."""

import contextlib
import importlib.util
import io
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location(
    "project_clean", Path(__file__).resolve().parents[1] / "clean.py"
)
clean = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(clean)


class CleanCommandsTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        root = patch.object(clean, "ROOT", self.root)
        root.start()
        self.addCleanup(root.stop)

    def run_clean(self, *arguments):
        with (
            contextlib.redirect_stdout(io.StringIO()) as output,
            contextlib.redirect_stderr(io.StringIO()) as errors,
        ):
            status = clean.run(list(arguments))
        return status, output.getvalue(), errors.getvalue()

    def test_individual_flags_select_only_their_own_category(self):
        for path in (".ruff_cache", "dist"):
            (self.root / path).mkdir()
        (self.root / "stale.pyc").touch()
        (self.root / "app.tsbuildinfo").touch()
        cases = (
            ("--caches", (".ruff_cache", "stale.pyc")),
            ("--build", ("dist", "app.tsbuildinfo")),
        )
        for flag, selected in cases:
            with self.subTest(flag=flag):
                status, output, _ = self.run_clean(flag)
                self.assertEqual(status, 0)
                targets = [
                    line.split()[-1]
                    for line in output.splitlines()
                    if line.startswith("  [")
                ]
                self.assertCountEqual(targets, selected)

    def test_default_selection_omits_paths_already_covered_by_parent(self):
        (self.root / ".ruff_cache").mkdir()
        (self.root / "dist").mkdir()
        (self.root / "dist/internal.tsbuildinfo").touch()
        status, output, _ = self.run_clean()
        self.assertEqual(status, 0)
        self.assertIn(".ruff_cache", output)
        self.assertIn("dist", output)
        self.assertNotIn("internal.tsbuildinfo", output)

    def test_build_ignores_protected_trees_and_preserves_docs_directories(self):
        for name in ("data", ".git", "outputs", "node_modules", "docs", "contracts"):
            directory = self.root / name / "nested" / "dist"
            directory.mkdir(parents=True)
            (directory / "cache.tsbuildinfo").touch()

        status, output, _ = self.run_clean("--build")

        self.assertEqual(status, 0)
        self.assertEqual(
            [
                line.split()[-1]
                for line in output.splitlines()
                if line.startswith("  [")
            ],
            [
                str(Path(name, "nested", "dist", "cache.tsbuildinfo"))
                for name in ("contracts", "docs")
            ],
        )

    def test_failed_deletion_returns_nonzero_and_keeps_cleaning(self):
        for path in (".ruff_cache", ".vite"):
            (self.root / path).mkdir()
        with patch.object(
            clean, "_remove", side_effect=[PermissionError("locked"), None]
        ) as remove:
            status, _, errors = self.run_clean("--caches", "--apply")
        self.assertEqual(status, 1)
        self.assertIn("locked", errors)
        self.assertEqual(remove.call_count, 2)

    def test_global_command_failure_is_reported_and_other_command_still_runs(self):
        with (
            patch.object(clean, "GLOBAL_TARGETS", ()),
            patch.object(clean.shutil, "which", return_value="test-only"),
            patch.object(
                clean.subprocess,
                "run",
                side_effect=[
                    subprocess.CalledProcessError(2, ("pnpm", "store", "prune")),
                    subprocess.CompletedProcess(("uv", "cache", "clean"), 0),
                ],
            ) as run,
        ):
            status, _, errors = self.run_clean("--global", "--apply", "--yes")
        self.assertEqual(status, 1)
        self.assertIn("pnpm store prune", errors)
        self.assertEqual(run.call_count, 2)
