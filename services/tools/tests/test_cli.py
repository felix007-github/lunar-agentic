"""Entrypoint validation must finish before creating a server or opening a port."""

import contextlib
import io
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from lunar_tools.__main__ import main

try:
    from .support import ProcessWorkspace, assert_independent_install
except ImportError:
    from support import ProcessWorkspace, assert_independent_install


class CLITests(unittest.TestCase):
    def test_explicit_stdio_transport(self):
        with patch("lunar_tools.__main__.create_server") as factory:
            main(["--transport", "stdio"])
        factory.return_value.run.assert_called_once_with(transport="stdio")

    def test_http_defaults_and_explicit_port_bind_only_loopback(self):
        for arguments, port in (
            ([], 4322),
            (["--transport", "streamable-http"], 4322),
            (["--transport", "streamable-http", "--port", "54321"], 54321),
        ):
            with (
                self.subTest(arguments=arguments),
                patch("lunar_tools.__main__.create_server") as factory,
            ):
                main(arguments)
                options = factory.return_value.run.call_args.kwargs
                self.assertEqual(options["transport"], "streamable-http")
                self.assertEqual(options["host"], "127.0.0.1")
                self.assertEqual(options["port"], port)

    def test_invalid_options_do_not_construct_a_server(self):
        for arguments in (
            ["--transport", "sse"],
            ["--host", "0.0.0.0"],
            ["--transport", "stdio", "--port", "4322"],
            *(
                ["--transport", "streamable-http", "--port", value]
                for value in ("0", "-1", "65536", "not-a-port")
            ),
        ):
            with (
                self.subTest(arguments=arguments),
                contextlib.redirect_stderr(io.StringIO()),
                patch("lunar_tools.__main__.create_server") as factory,
            ):
                with self.assertRaises(SystemExit) as raised:
                    main(arguments)
                self.assertEqual(raised.exception.code, 2)
                factory.assert_not_called()

    def test_real_module_and_installed_script_help_and_invalid_options(self):
        assert_independent_install(self)
        workspace = ProcessWorkspace()
        try:
            script = Path(sys.executable).with_name(
                "legal-mcp.exe" if sys.platform == "win32" else "legal-mcp"
            )
            self.assertTrue(script.is_file())
            primary = Path(sys.executable).with_name(
                "tools.exe" if sys.platform == "win32" else "tools"
            )
            self.assertTrue(primary.is_file())
            for command in (
                [sys.executable, "-I", "-B", "-m", "lunar_tools"],
                [str(primary)],
                [str(script)],
            ):
                for arguments, code in (
                    (["--help"], 0),
                    (["--host", "0.0.0.0"], 2),
                    (["--transport", "stdio", "--port", "4322"], 2),
                ):
                    with self.subTest(command=command, arguments=arguments):
                        result = subprocess.run(
                            [*command, *arguments],
                            cwd=workspace.directory,
                            env=workspace.environment,
                            capture_output=True,
                            timeout=15,
                            encoding="utf-8",
                            check=False,
                        )
                        self.assertEqual(result.returncode, code, result.stderr)
                        self.assertNotIn("Traceback", result.stderr)
                        if code == 0:
                            self.assertIn("streamable-http", result.stdout)
                        else:
                            self.assertEqual(result.stdout, "")
            workspace.assert_readonly(self)
        finally:
            workspace.close()


if __name__ == "__main__":
    unittest.main()
