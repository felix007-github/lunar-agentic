"""Local database commands must isolate tests and gate configuration changes."""

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "postgres.py"
SPEC = importlib.util.spec_from_file_location("project_postgres", SCRIPT)
postgres = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(postgres)


class PostgresCommandsTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.state = self.root / "data/postgres"
        self.value = {
            "port": 55432,
            "database": "lunar_agentic",
            "user": "lunar",
            "password": "test-only-password",
            "test_database": "lunar_agentic_test",
        }

    def test_runner_propagates_failure_and_never_uses_the_business_database(self):
        python = (
            self.root
            / "services/lunar-api/.venv"
            / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
        )
        python.parent.mkdir(parents=True)
        python.touch()
        with (
            patch.object(postgres, "ROOT", self.root),
            patch.object(postgres, "configuration", return_value=self.value),
            patch.object(postgres, "start"),
            patch.object(
                postgres.subprocess,
                "run",
                return_value=subprocess.CompletedProcess([], 7),
            ) as run,
        ):
            self.assertEqual(postgres.test_database(), 7)
        environment = run.call_args.kwargs["env"]
        self.assertEqual(environment["DATABASE_URL"], "")
        self.assertTrue(
            environment["TEST_DATABASE_URL"].endswith("/lunar_agentic_test")
        )
        self.assertIs(run.call_args.kwargs["stdout"], sys.stdout)
        self.assertIs(run.call_args.kwargs["stderr"], sys.stderr)

    def test_test_database_cannot_equal_the_business_database(self):
        with self.assertRaisesRegex(RuntimeError, "must differ"):
            postgres.database_url(
                {**self.value, "test_database": "lunar_agentic"}, testing=True
            )

    def test_invalid_test_target_is_rejected_before_starting_postgres(self):
        with (
            patch.object(
                postgres,
                "configuration",
                return_value={**self.value, "test_database": self.value["database"]},
            ),
            patch.object(postgres, "start") as start,
            patch.object(postgres.subprocess, "run") as run,
            self.assertRaisesRegex(RuntimeError, "must differ"),
        ):
            postgres.test_database()
        start.assert_not_called()
        run.assert_not_called()

    def test_configure_refuses_an_unverified_or_different_target_without_editing_env(
        self,
    ):
        self.state.mkdir(parents=True)
        env = self.root / "services/lunar-api/.env"
        env.parent.mkdir(parents=True)
        env.write_text("AI_TOKEN=preserved\n", encoding="utf-8")
        with (
            patch.object(postgres, "ROOT", self.root),
            patch.object(postgres, "STATE", self.state),
            patch.object(postgres, "configuration", return_value=self.value),
            patch.object(postgres, "run_binary") as run,
        ):
            with self.assertRaisesRegex(RuntimeError, "database must be empty"):
                postgres.configure()
            run.assert_called_once()
            run.reset_mock()
            (self.state / "migration-current.json").write_text(
                json.dumps(
                    {
                        "verified": True,
                        "schemaPrefix": "lunar",
                        "target": {},
                    }
                )
            )
            with self.assertRaisesRegex(RuntimeError, "different PostgreSQL"):
                postgres.configure()
        run.assert_not_called()
        self.assertEqual(env.read_text(encoding="utf-8"), "AI_TOKEN=preserved\n")

    def test_configure_fresh_empty_database_without_a_legacy_migration(self):
        self.state.mkdir(parents=True)
        env = self.root / "services/lunar-api/.env"
        env.parent.mkdir(parents=True)
        env.write_text("AI_MODEL=preserved\n", encoding="utf-8")
        with (
            patch.object(postgres, "ROOT", self.root),
            patch.object(postgres, "STATE", self.state),
            patch.object(postgres, "configuration", return_value=self.value),
            patch.object(
                postgres,
                "run_binary",
                return_value=subprocess.CompletedProcess([], 0, "1\n"),
            ) as run,
        ):
            postgres.configure()
        self.assertIn("NOT EXISTS", run.call_args.kwargs["query"])
        self.assertIn("pg_class", run.call_args.kwargs["query"])
        self.assertIn("AI_MODEL=preserved\n", env.read_text(encoding="utf-8"))
        self.assertIn("DATABASE_SCHEMA_PREFIX=lunar\n", env.read_text(encoding="utf-8"))

    def test_configure_requires_the_database_migration_record_and_preserves_other_settings(
        self,
    ):
        self.state.mkdir(parents=True)
        env = self.root / "services/lunar-api/.env"
        env.parent.mkdir(parents=True)
        env.write_text(
            "AI_TOKEN=preserved\nDATABASE_SCHEMA_PREFIX=old\n", encoding="utf-8"
        )
        (self.state / "migration-current.json").write_text(
            json.dumps(
                {
                    "verified": True,
                    "schemaPrefix": "verified",
                    "id": "pg-" + "a" * 32,
                    "target": {
                        "database": "lunar_agentic",
                        "host": "127.0.0.1/32",
                        "port": 55432,
                    },
                }
            )
        )
        with (
            patch.object(postgres, "ROOT", self.root),
            patch.object(postgres, "STATE", self.state),
            patch.object(postgres, "configuration", return_value=self.value),
            patch.object(
                postgres,
                "run_binary",
                return_value=subprocess.CompletedProcess([], 0, "1\n"),
            ),
        ):
            postgres.configure()
        result = env.read_text(encoding="utf-8")
        self.assertIn("AI_TOKEN=preserved\n", result)
        self.assertIn("DATABASE_SCHEMA_PREFIX=verified\n", result)
        self.assertNotIn("DATABASE_SCHEMA_PREFIX=old", result)


if __name__ == "__main__":
    unittest.main()


class PostgresOnboardingTest(unittest.TestCase):
    def test_identifiers_are_validated_and_literals_are_escaped(self):
        self.assertEqual(postgres._identifier("lunar_agentic", "database"), "lunar_agentic")
        for value in ("Lunar", "bad-name", "", "x" * 41):
            with self.assertRaises(RuntimeError):
                postgres._identifier(value, "database")
        self.assertEqual(postgres._sql_literal("a'b"), "a''b")

    @unittest.skipIf(sys.platform == "win32", "POSIX runtime linking only")
    def test_install_links_a_local_postgresql_bindir(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            bindir = root / "postgres/bin"
            bindir.mkdir(parents=True)
            for name in ("postgres", "initdb", "pg_ctl", "psql"):
                (bindir / name).touch()
            runtime = root / ".runtime/postgresql"
            with (
                patch.object(postgres, "RUNTIME", runtime),
                patch.object(postgres, "_posix_bindirs", return_value=[bindir]),
            ):
                postgres.install()
            self.assertTrue((runtime / "bin").is_symlink())
            self.assertEqual((runtime / "bin").resolve(), bindir.resolve())
