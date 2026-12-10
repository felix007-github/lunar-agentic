"""Start isolated development services without installing or changing dependencies."""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOST = "127.0.0.1"
DEFAULT_PORTS = {"web": 5100, "api": 8000, "tools": 4322}
WEB_HEALTH_PATH = "/__lunar_dev_health"
PROFILES = {
    "all": ("tools", "api", "web"),
    "studio": ("api", "web"),
}
PROJECTS = {
    "api": (
        "lunar-api",
        "lunar_api",
        (
            "uvicorn",
            "fastapi",
            "lunar_gateway",
            "langgraph",
            "langgraph.checkpoint.postgres.aio",
            "psycopg",
            "psycopg_pool",
            "argon2",
            "mcp",
            "lunar_api",
        ),
    ),
    "tools": ("tools", "lunar_tools", ("mcp", "lunar_tools")),
}


class LaunchError(RuntimeError):
    pass


@dataclass(frozen=True)
class Service:
    name: str
    cwd: Path
    argv: tuple[str, ...]
    env: dict[str, str]
    port: int
    health_path: str | None
    identity: str | None = None
    imports: tuple[str, ...] = ()

    @property
    def url(self) -> str:
        return f"http://{HOST}:{self.port}"


def port_number(value: str) -> int:
    try:
        port = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(
            "port must be an integer from 1 to 65535"
        ) from None
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("port must be an integer from 1 to 65535")
    return port


def positive_seconds(value: str) -> float:
    try:
        result = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError("timeout must be a positive number") from None
    if not 0 < result <= 600:
        raise argparse.ArgumentTypeError("timeout must be between 0 and 600 seconds")
    return result


def arguments(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=PROFILES, default="all")
    parser.add_argument(
        "--no-web", action="store_true", help="start the selected backends only"
    )
    parser.add_argument(
        "--local-admin",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="seed admin/Abc123 only when no users exist (local development default)",
    )
    for name, port in DEFAULT_PORTS.items():
        parser.add_argument(f"--{name}-port", type=port_number, default=port)
    parser.add_argument(
        "--data-root",
        type=Path,
        help="absolute private data directory; existing service data is otherwise preserved",
    )
    parser.add_argument("--startup-timeout", type=positive_seconds, default=60.0)
    parser.add_argument("--shutdown-timeout", type=positive_seconds, default=5.0)
    parser.add_argument(
        "--check",
        action="store_true",
        help="validate dependencies and free ports without starting services",
    )
    parser.add_argument(
        "--smoke",
        action="store_true",
        help="exit after all services become ready, cleaning up owned processes",
    )
    result = parser.parse_args(argv)
    if result.data_root is not None and not result.data_root.is_absolute():
        parser.error("--data-root must be an absolute path")
    return result


def build_services(
    options: argparse.Namespace,
    root: Path = ROOT,
    inherited: dict[str, str] | None = None,
) -> list[Service]:
    environment = dict(os.environ if inherited is None else inherited)
    ports = {name: getattr(options, f"{name}_port") for name in DEFAULT_PORTS}
    urls = {name: f"http://{HOST}:{port}" for name, port in ports.items()}
    overrides = {
        "api": {
            "HOST": HOST,
            "PORT": str(ports["api"]),
            "LUNAR_API_PORT": str(ports["api"]),
            "FRONTEND_PORT": str(ports["web"]),
            "LUNAR_FRONTEND_PORT": str(ports["web"]),
            "RELOAD": "false",
            "AUTH_LOCAL_ADMIN": (
                str(options.local_admin).lower()
                if options.local_admin is not None
                else environment.get("AUTH_LOCAL_ADMIN", "true")
            ),
            "TOOLS_MCP_URL": urls["tools"] + "/mcp",
        },
        "tools": {},
        "web": {
            "LUNAR_FRONTEND_PORT": str(ports["web"]),
            "FRONTEND_PORT": str(ports["web"]),
            "LUNAR_API_PORT": str(ports["api"]),
            "VITE_API_URL": "/api",
            "VITE_CORE_API_URL": "/api",
            "VITE_LEGAL_API_URL": "/api/legal",
            "VITE_AI_EDITOR_ENDPOINT": "/api/ai-editor/chat",
            "VITE_AI_RETRIEVAL_ENDPOINT": "/api/ai-editor/retrieval",
            "VITE_AI_VALIDATION_ENDPOINT": "/api/ai-editor/validation",
        },
    }
    if options.data_root is not None:
        overrides["api"]["DATA_DIR"] = str(options.data_root.resolve())
    services = []
    for name in PROFILES[options.profile]:
        if name == "web" and options.no_web:
            continue
        child_env = {**environment, "PYTHONUTF8": "1", **overrides[name]}
        if name == "web":
            cwd = root / "frontend"
            node = shutil.which("node") or "node"
            services.append(
                Service(
                    name,
                    cwd,
                    (node, str(cwd / "node_modules/vite/bin/vite.js"), "--host", HOST),
                    child_env,
                    ports[name],
                    WEB_HEALTH_PATH,
                    "lunar-web",
                )
            )
            continue
        directory, module, imports = PROJECTS[name]
        cwd = root / "services" / directory
        child_env["VIRTUAL_ENV"] = str(cwd / ".venv")
        python = (
            cwd / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        )
        command = [str(python), "-B", "-m", module]
        if name == "api":
            command.append("--no-reload")
        if name == "tools":
            command.extend(
                ("--transport", "streamable-http", "--port", str(ports[name]))
            )
        identity = "lunar-api" if name == "api" else None
        services.append(
            Service(
                name,
                cwd,
                tuple(command),
                child_env,
                ports[name],
                None if name == "tools" else "/health",
                identity,
                imports,
            )
        )
    return services


def hidden_window() -> dict:
    if os.name != "nt":
        return {}
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = subprocess.SW_HIDE
    return {"startupinfo": startup}


def preflight(services: list[Service]) -> None:
    seen: dict[int, str] = {}
    for service in services:
        if service.port in seen:
            raise LaunchError(
                f"Port {service.port} is assigned to both {seen[service.port]} and {service.name}."
            )
        seen[service.port] = service.name
        with socket.socket() as listener:
            if os.name == "nt":
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                # A socket that just released the port can linger in TIME_WAIT;
                # rebinding without SO_REUSEADDR fails there. It still refuses a
                # port that another process is actively listening on.
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                listener.bind((HOST, service.port))
            except OSError as error:
                raise LaunchError(
                    f"Port {service.port} ({service.name}) is occupied or unavailable; no existing process was stopped."
                ) from error
    for service in services:
        executable = Path(service.argv[0])
        if not executable.is_file():
            raise LaunchError(
                f"{service.name}: interpreter not found: {executable}. Run scripts/setup.py first."
            )
        if service.name == "web":
            if not Path(service.argv[1]).is_file():
                raise LaunchError(
                    "Web dependencies are missing. Run scripts/setup.py first."
                )
            command = [service.argv[0], "--version"]
        else:
            command = [
                service.argv[0],
                "-I",
                "-B",
                "-c",
                "import importlib; "
                + "; ".join(
                    f"importlib.import_module({name!r})" for name in service.imports
                ),
            ]
        try:
            result = subprocess.run(
                command,
                check=False,
                cwd=service.cwd,
                env=service.env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                **hidden_window(),
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise LaunchError(
                f"{service.name}: dependency check failed. Run scripts/setup.py first."
            ) from error
        if result.returncode:
            raise LaunchError(
                f"{service.name}: installed dependencies cannot be imported. Run scripts/setup.py first.\n{result.stderr[-2000:]}"
            )


class WindowsJob:
    """A suspended child joins an owned job before it can spawn descendants."""

    def __init__(self, process: subprocess.Popen):
        from ctypes import wintypes

        class BasicLimits(ctypes.Structure):
            _fields_ = [
                ("process_time", ctypes.c_int64),
                ("job_time", ctypes.c_int64),
                ("flags", wintypes.DWORD),
                ("min_working_set", ctypes.c_size_t),
                ("max_working_set", ctypes.c_size_t),
                ("active_processes", wintypes.DWORD),
                ("affinity", ctypes.c_size_t),
                ("priority", wintypes.DWORD),
                ("scheduling", wintypes.DWORD),
            ]

        class IOCounts(ctypes.Structure):
            _fields_ = [
                (name, ctypes.c_uint64)
                for name in (
                    "read_ops",
                    "write_ops",
                    "other_ops",
                    "read_bytes",
                    "write_bytes",
                    "other_bytes",
                )
            ]

        class ExtendedLimits(ctypes.Structure):
            _fields_ = [
                ("basic", BasicLimits),
                ("io", IOCounts),
                ("process_memory", ctypes.c_size_t),
                ("job_memory", ctypes.c_size_t),
                ("peak_process_memory", ctypes.c_size_t),
                ("peak_job_memory", ctypes.c_size_t),
            ]

        class ThreadEntry(ctypes.Structure):
            _fields_ = [
                ("size", wintypes.DWORD),
                ("usage", wintypes.DWORD),
                ("id", wintypes.DWORD),
                ("owner", wintypes.DWORD),
                ("base_priority", wintypes.LONG),
                ("delta_priority", wintypes.LONG),
                ("flags", wintypes.DWORD),
            ]

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        signatures = {
            "CreateJobObjectW": ([ctypes.c_void_p, wintypes.LPCWSTR], wintypes.HANDLE),
            "SetInformationJobObject": (
                [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD],
                wintypes.BOOL,
            ),
            "AssignProcessToJobObject": (
                [wintypes.HANDLE, wintypes.HANDLE],
                wintypes.BOOL,
            ),
            "OpenProcess": (
                [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD],
                wintypes.HANDLE,
            ),
            "CreateToolhelp32Snapshot": (
                [wintypes.DWORD, wintypes.DWORD],
                wintypes.HANDLE,
            ),
            "Thread32First": (
                [wintypes.HANDLE, ctypes.POINTER(ThreadEntry)],
                wintypes.BOOL,
            ),
            "Thread32Next": (
                [wintypes.HANDLE, ctypes.POINTER(ThreadEntry)],
                wintypes.BOOL,
            ),
            "OpenThread": (
                [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD],
                wintypes.HANDLE,
            ),
            "ResumeThread": ([wintypes.HANDLE], wintypes.DWORD),
            "CloseHandle": ([wintypes.HANDLE], wintypes.BOOL),
        }
        for name, (args, result) in signatures.items():
            method = getattr(kernel, name)
            method.argtypes, method.restype = args, result
        self.kernel, self.handle = kernel, kernel.CreateJobObjectW(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            limits = ExtendedLimits()
            limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if not kernel.SetInformationJobObject(
                self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)
            ):
                raise ctypes.WinError(ctypes.get_last_error())
            target = kernel.OpenProcess(
                0x0101, False, process.pid
            )  # SET_QUOTA | TERMINATE
            if not target:
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                if not kernel.AssignProcessToJobObject(self.handle, target):
                    raise ctypes.WinError(ctypes.get_last_error())
            finally:
                kernel.CloseHandle(target)
            snapshot = kernel.CreateToolhelp32Snapshot(4, 0)  # TH32CS_SNAPTHREAD
            if snapshot in (None, ctypes.c_void_p(-1).value):
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                entry = ThreadEntry()
                entry.size = ctypes.sizeof(entry)
                more, resumed = (
                    kernel.Thread32First(snapshot, ctypes.byref(entry)),
                    False,
                )
                while more:
                    if entry.owner == process.pid:
                        thread = kernel.OpenThread(
                            2, False, entry.id
                        )  # THREAD_SUSPEND_RESUME
                        if not thread:
                            raise ctypes.WinError(ctypes.get_last_error())
                        try:
                            if kernel.ResumeThread(thread) == 0xFFFFFFFF:
                                raise ctypes.WinError(ctypes.get_last_error())
                            resumed = True
                        finally:
                            kernel.CloseHandle(thread)
                        break
                    more = kernel.Thread32Next(snapshot, ctypes.byref(entry))
                if not resumed:
                    raise LaunchError(
                        "Could not resume the owned Windows child process."
                    )
            finally:
                kernel.CloseHandle(snapshot)
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None


class ManagedChild:
    def __init__(self, service: Service, emit: Callable[[str], None] = print):
        self.service, self.job = service, None
        self.stopped = False
        options = hidden_window()
        if os.name == "nt":
            options["creationflags"] = (
                subprocess.CREATE_NEW_PROCESS_GROUP | 0x4
            )  # CREATE_SUSPENDED
        else:
            options["start_new_session"] = True
        self.process = subprocess.Popen(
            service.argv,
            cwd=service.cwd,
            env=service.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            **options,
        )
        try:
            if os.name == "nt":
                self.job = WindowsJob(self.process)
        except BaseException:
            self.process.kill()
            self.process.wait(timeout=5)
            if self.process.stdout:
                self.process.stdout.close()
            raise

        def relay():
            assert self.process.stdout is not None
            for line in self.process.stdout:
                emit(f"[{service.name}] {line.rstrip()}")

        self.relay = threading.Thread(
            target=relay, name=f"dev-{service.name}", daemon=True
        )
        self.relay.start()

    def stop(self, timeout: float) -> None:
        if self.stopped:
            return
        try:
            if os.name == "nt":
                if self.process.poll() is None:
                    try:
                        self.process.send_signal(signal.CTRL_BREAK_EVENT)
                    except OSError:
                        pass  # A desktop parent may have no console; the owned job still bounds cleanup.
            else:
                try:
                    os.killpg(self.process.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
            try:
                self.process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                pass
        finally:
            if self.job is not None:
                self.job.close()
            elif os.name != "nt":
                try:
                    os.killpg(self.process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            elif self.process.poll() is None:
                self.process.kill()
            self.process.wait(timeout=5)
            self.relay.join(timeout=1)
            if self.process.stdout and not self.relay.is_alive():
                self.process.stdout.close()
            self.stopped = True


def ready(service: Service) -> bool:
    if service.health_path is None:
        try:
            with socket.create_connection((HOST, service.port), timeout=0.5):
                return True
        except OSError:
            return False
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(service.url + service.health_path, timeout=1) as response:
            if response.status != 200:
                return False
            content_type = response.headers.get("Content-Type", "").split(";", 1)[0]
            if content_type.strip().lower() != "application/json":
                return False
            value = json.loads(response.read(65536))
            return (
                isinstance(value, dict)
                and value.get("status") == "ok"
                and (
                    service.identity is None or value.get("service") == service.identity
                )
            )
    except (OSError, ValueError, urllib.error.URLError):
        return False


def supervise(
    services: list[Service],
    startup_timeout: float,
    shutdown_timeout: float,
    smoke: bool = False,
    emit: Callable[[str], None] = print,
) -> None:
    children: list[ManagedChild] = []
    waiting: set[str] = set()
    pending_web = [service for service in services if service.name == "web"]

    def start(service: Service) -> None:
        child = ManagedChild(service, emit)
        children.append(child)
        waiting.add(service.name)
        emit(f"[{service.name}] starting PID {child.process.pid} at {service.url}")

    try:
        for service in services:
            if service.name != "web":
                start(service)
        deadline = time.monotonic() + startup_timeout
        while True:
            for child in children:
                code = child.process.poll()
                if code is not None:
                    raise LaunchError(
                        f"{child.service.name} exited unexpectedly ({code})."
                    )
                if child.service.name in waiting and ready(child.service):
                    waiting.remove(child.service.name)
                    suffix = (
                        "TCP ready; MCP protocol not probed"
                        if child.service.health_path is None
                        else "ready"
                    )
                    emit(f"[{child.service.name}] {suffix}: {child.service.url}")
            if not waiting:
                if not pending_web:
                    break
                if time.monotonic() >= deadline:
                    raise LaunchError(
                        "Startup timed out: "
                        + ", ".join(service.name for service in pending_web)
                    )
                # An already-open browser can reconnect as soon as Vite listens.
                # Keep it behind the backend readiness gate, not just spawn order.
                for service in pending_web:
                    start(service)
                pending_web.clear()
                continue
            if time.monotonic() >= deadline:
                raise LaunchError("Startup timed out: " + ", ".join(sorted(waiting)))
            time.sleep(0.1)
        emit(
            "Platform ready. Health checks do not call models. Ctrl+C stops only these owned processes."
        )
        if smoke:
            return
        while True:
            for child in children:
                if child.process.poll() is not None:
                    raise LaunchError(
                        f"{child.service.name} exited unexpectedly ({child.process.returncode})."
                    )
            time.sleep(0.25)
    finally:
        previous = {}
        if threading.current_thread() is threading.main_thread():
            for stop_signal in (
                signal.SIGINT,
                signal.SIGTERM,
                getattr(signal, "SIGBREAK", signal.SIGINT),
            ):
                if stop_signal not in previous:
                    previous[stop_signal] = signal.signal(stop_signal, signal.SIG_IGN)
        failures = []
        try:
            for child in reversed(children):
                try:
                    child.stop(shutdown_timeout)
                except (OSError, subprocess.TimeoutExpired) as error:
                    failures.append(f"{child.service.name}: {error}")
        finally:
            for stop_signal, handler in previous.items():
                signal.signal(stop_signal, handler)
        if failures:
            raise LaunchError("Owned process cleanup failed: " + "; ".join(failures))


def ensure_project_database(services: list[Service], root: Path = ROOT) -> None:
    """Start only this project's explicitly configured local PostgreSQL."""
    api = next((service for service in services if service.name == "api"), None)
    state = root / "data" / "postgres" / "connection.json"
    if api is None or not state.is_file():
        return
    # Resolve .env precedence with the API's own configuration class. Neither
    # connection URLs nor passwords leave this probe's memory or reach logs.
    probe = """
import json,sys
from pathlib import Path
from urllib.parse import urlsplit
from lunar_api.config import Settings
value=json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
url=urlsplit(Settings().database_url or '')
local=(url.scheme in ('postgresql','postgres') and url.hostname=='127.0.0.1'
       and url.port==value['port'] and url.path=='/'+value['database'])
raise SystemExit(0 if local else 3)
"""
    result = subprocess.run(
        [api.argv[0], "-c", probe, str(state)],
        cwd=api.cwd,
        env=api.env,
        capture_output=True,
        text=True,
        check=False,
        **hidden_window(),
    )
    if result.returncode == 3:
        return
    if result.returncode:
        raise LaunchError("Cannot validate project PostgreSQL configuration.")
    started = subprocess.run(
        [sys.executable, str(root / "scripts" / "postgres.py"), "start"],
        cwd=root,
        env=api.env,
        capture_output=True,
        text=True,
        check=False,
        **hidden_window(),
    )
    if started.returncode:
        raise LaunchError(
            "Project PostgreSQL did not start; run scripts/postgres.py start for details."
        )
    print(
        "Project PostgreSQL ready; it remains separate from the application processes.",
        flush=True,
    )


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    options = arguments(argv)
    previous = {}
    if threading.current_thread() is threading.main_thread():

        def stop_requested(_number, _frame):
            raise KeyboardInterrupt

        for stop_signal in (
            signal.SIGTERM,
            getattr(signal, "SIGBREAK", signal.SIGTERM),
        ):
            if stop_signal not in previous:
                previous[stop_signal] = signal.signal(stop_signal, stop_requested)
    try:
        services = build_services(options)
        preflight(services)
        print(
            "Launcher ports override service/frontend port settings for this process only; model .env and existing data stay service-local.",
            flush=True,
        )
        if options.check:
            for service in services:
                print(f"{service.name}: {service.url} (cwd: {service.cwd})", flush=True)
            return 0
        ensure_project_database(services)
        supervise(
            services,
            options.startup_timeout,
            options.shutdown_timeout,
            options.smoke,
            lambda line: print(line, flush=True),
        )
        return 0
    except KeyboardInterrupt:
        print("Platform stopped.", flush=True)
        return 130
    except (LaunchError, OSError) as error:
        print(f"Cannot start platform: {error}", file=sys.stderr, flush=True)
        return 1
    finally:
        for stop_signal, handler in previous.items():
            signal.signal(stop_signal, handler)


if __name__ == "__main__":
    raise SystemExit(main())
