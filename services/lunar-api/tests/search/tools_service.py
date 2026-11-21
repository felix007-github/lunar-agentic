"""Run the separately installed Tools service; Agent tests never import its code."""

import atexit
import json
import os
import shutil
import socket
import subprocess
import time
from pathlib import Path
from uuid import uuid4

TOOLS = Path(__file__).resolve().parents[3] / "tools"
_shared = None


class ToolsServer:
    def __init__(self, *, control=None, port=None):
        self.root = TOOLS / ".cache" / "integration"
        self.directory = self.root / str(uuid4())
        self.directory.mkdir(parents=True)
        self.control_file = self.directory / "control.json"
        self.control = control or {}
        self.update(**self.control)
        if port is None:
            with socket.socket() as listener:
                listener.bind(("127.0.0.1", 0))
                port = listener.getsockname()[1]
        self.port = port
        self.url = f"http://127.0.0.1:{port}/mcp"
        self.process = None
        self.log = None

    def update(self, **changes):
        self.control.update(changes)
        temporary = self.control_file.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.control), encoding="utf-8")
        temporary.replace(self.control_file)

    def start(self):
        python = TOOLS / (
            ".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python"
        )
        if not python.is_file():
            raise AssertionError(
                "Run setup: the Tools service needs its own installed virtual environment"
            )
        environment = {
            key: os.environ[key]
            for key in (
                "SYSTEMROOT",
                "WINDIR",
                "COMSPEC",
                "PATH",
                "PATHEXT",
                "TEMP",
                "TMP",
            )
            if key in os.environ
        }
        environment.update(
            PYTHONUTF8="1",
            PYTHONIOENCODING="utf-8",
            HOME=str(self.directory),
            USERPROFILE=str(self.directory),
            APPDATA=str(self.directory),
            LOCALAPPDATA=str(self.directory),
        )
        self.log = (self.directory / "server.log").open("a+", encoding="utf-8")
        self.process = subprocess.Popen(
            [
                str(python),
                "-I",
                "-B",
                str(TOOLS / "tests" / "http_fixture.py"),
                "--port",
                str(self.port),
                "--control",
                str(self.control_file),
            ],
            cwd=self.directory,
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=self.log,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise AssertionError("Tools fixture exited: " + self.diagnostics())
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=0.1):
                    return self
            except OSError:
                time.sleep(0.03)
        raise AssertionError("Tools fixture did not listen: " + self.diagnostics())

    def diagnostics(self):
        self.log.flush()
        self.log.seek(0)
        return self.log.read()

    def calls(self):
        path = self.control_file.with_suffix(".calls.jsonl")
        return (
            [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
            if path.exists()
            else []
        )

    def stop(self):
        if self.process is not None and self.process.poll() is None:
            if os.name == "nt":
                subprocess.run(
                    [
                        str(Path(os.environ["SYSTEMROOT"]) / "System32/taskkill.exe"),
                        "/PID",
                        str(self.process.pid),
                        "/T",
                        "/F",
                    ],
                    capture_output=True,
                    timeout=10,
                    check=False,
                )
            else:
                self.process.terminate()
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=10)
        if self.log is not None:
            self.log.close()
            self.log = None

    def close(self):
        self.stop()
        assert self.directory.resolve().parent == self.root.resolve()
        for attempt in range(6):
            try:
                shutil.rmtree(self.directory)
                return
            except PermissionError as error:
                if getattr(error, "winerror", None) != 32 or attempt == 5:
                    raise
                time.sleep(0.05 * 2**attempt)


def ensure_tools():
    global _shared
    configured = os.getenv("TOOLS_MCP_URL")
    if configured:
        return configured
    if _shared is None:
        _shared = ToolsServer().start()
        atexit.register(_shared.close)
    os.environ["TOOLS_MCP_URL"] = _shared.url
    return _shared.url
