"""Process fixtures shared by real transport and installed-distribution tests."""

import importlib.util
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

FORBIDDEN_PACKAGES = ("legal_search", "rsi_memory", "langgraph", "fastapi", "dotenv")


def isolated_environment(directory):
    # Do not forward model credentials, PYTHONPATH, proxy settings, or user configuration.
    environment = {
        name: os.environ[name]
        for name in (
            "SYSTEMROOT",
            "WINDIR",
            "COMSPEC",
            "PATH",
            "PATHEXT",
            "TEMP",
            "TMP",
        )
        if name in os.environ
    }
    environment.update(
        {
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONDONTWRITEBYTECODE": "1",
            "HOME": str(directory),
            "USERPROFILE": str(directory),
            "APPDATA": str(directory),
            "LOCALAPPDATA": str(directory),
            "AI_ENV_FILE": str(directory / "invalid-model-config.env"),
            "AI_GATEWAY_ENDPOINT": "not-a-model-url",
            "AI_BASE_URL": "not-a-model-url",
            "AI_API_KEY": "test-not-a-secret",
            "AI_GATEWAY_TENANT_KEY": "test-not-a-secret",
            "LEGAL_SEARCH_PORT": "not-an-http-port",
            "LEGAL_DATA_DIR": str(directory / "forbidden-business-data"),
        }
    )
    return environment


class ProcessWorkspace:
    def __init__(self):
        self.root = Path(__file__).resolve().parents[1] / ".cache" / "tests"
        self.directory = self.root / str(uuid4())
        self.directory.mkdir(parents=True)
        (self.directory / ".env").write_text(
            "LEGAL_SEARCH_PORT=not-an-http-port\n", encoding="utf-8"
        )
        (self.directory / "invalid-model-config.env").write_text(
            "AI_ENV_FILE=invalid-model-config.env\n",
            encoding="utf-8",
        )
        self.environment = isolated_environment(self.directory)
        self.processes = []

    def launch(self, *arguments):
        log = (self.directory / f"process-{len(self.processes)}.log").open(
            "w+", encoding="utf-8"
        )
        process = subprocess.Popen(
            arguments,
            cwd=self.directory,
            env=self.environment,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        self.processes.append((process, log))
        return process

    def diagnostics(self):
        logs = []
        for _, log in self.processes:
            log.flush()
            log.seek(0)
            logs.append(log.read())
        return "\n".join(logs)

    def stop(self):
        for process, log in reversed(self.processes):
            if process.poll() is None:
                if os.name == "nt":
                    # A venv's python.exe can be a launcher with its own child.
                    # Stop the entire tree we started before deleting its logs.
                    subprocess.run(
                        [
                            str(
                                Path(os.environ["SYSTEMROOT"])
                                / "System32"
                                / "taskkill.exe"
                            ),
                            "/PID",
                            str(process.pid),
                            "/T",
                            "/F",
                        ],
                        capture_output=True,
                        timeout=10,
                        check=False,
                    )
                else:
                    process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=10)
            log.flush()

    def close(self):
        self.stop()
        for _, log in self.processes:
            log.close()
        if self.directory.resolve().parent != self.root.resolve():
            raise AssertionError("Refusing to remove a fixture outside its test root")
        for attempt in range(6):
            try:
                shutil.rmtree(self.directory)
                break
            except PermissionError as error:
                if getattr(error, "winerror", None) != 32 or attempt == 5:
                    raise
                time.sleep(0.05 * 2**attempt)

    def assert_readonly(self, case):
        case.assertFalse((self.directory / "forbidden-business-data").exists())
        case.assertEqual(list(self.directory.rglob("*.sqlite3")), [])
        case.assertEqual(list(self.directory.rglob("*.db")), [])
        names = {path.name for path in self.directory.iterdir()}
        expected = {".env", "invalid-model-config.env"} | {
            f"process-{index}.log" for index in range(len(self.processes))
        }
        case.assertEqual(
            names, expected, "MCP transports must not create application state"
        )


def available_port():
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        return server.getsockname()[1]


def wait_for_port(process, port, diagnostics):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise AssertionError(f"MCP server exited before listening: {diagnostics()}")
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                return
        except OSError:
            time.sleep(0.05)
    raise AssertionError(f"MCP server did not listen: {diagnostics()}")


def assert_independent_install(case):
    for name in FORBIDDEN_PACKAGES:
        case.assertIsNone(
            importlib.util.find_spec(name), f"{name} must not be installed"
        )
    if os.environ.get("LEGAL_TOOLS_EXPECT_INSTALLED") == "1":
        repository = Path(os.environ["LEGAL_TOOLS_REPO_ROOT"]).resolve()
        for name in ("lunar_tools", "lunar_tools.capabilities.legal"):
            location = Path(importlib.util.find_spec(name).origin).resolve()
            case.assertTrue(
                location.is_relative_to(Path(sys.prefix).resolve()), str(location)
            )
            case.assertFalse(location.is_relative_to(repository), str(location))
        for entry in sys.path:
            case.assertFalse(Path(entry).resolve().is_relative_to(repository), entry)
