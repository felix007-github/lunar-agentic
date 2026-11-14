import unittest
from pathlib import Path
from unittest.mock import patch

from rsi_memory.__main__ import main


class CliTests(unittest.TestCase):
    def test_environment_port_and_default_reload(self):
        with patch.dict("os.environ", {"BACKEND_PORT": "4329"}), \
                patch("sys.argv", ["rsi-memory"]), \
                patch("rsi_memory.__main__.load_dotenv"), \
                patch("rsi_memory.__main__.uvicorn.run") as run:
            main()
        self.assertEqual(run.call_args.args, ("rsi_memory.api.application:create_app",))
        self.assertEqual(run.call_args.kwargs["port"], 4329)
        self.assertEqual(run.call_args.kwargs["host"], "127.0.0.1")
        self.assertTrue(run.call_args.kwargs["reload"])
        self.assertEqual(Path(run.call_args.kwargs["reload_dirs"][0]).name, "rsi_memory")

    def test_explicit_port_and_no_reload(self):
        with patch("sys.argv", ["rsi-memory", "--port", "4330", "--no-reload"]), \
                patch("rsi_memory.__main__.load_dotenv"), \
                patch("rsi_memory.__main__.uvicorn.run") as run:
            main()
        self.assertEqual(run.call_args.kwargs["port"], 4330)
        self.assertFalse(run.call_args.kwargs["reload"])
        self.assertIsNone(run.call_args.kwargs["reload_dirs"])
