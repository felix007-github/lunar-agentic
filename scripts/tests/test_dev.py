"""The launcher owns routing and processes, never model requests or installation."""

import ctypes
import importlib.util
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stderr
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location(
    "platform_dev", Path(__file__).parents[1] / "dev.py"
)
dev = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = dev
SPEC.loader.exec_module(dev)


def unused_port():
    with socket.socket() as listener:
        listener.bind((dev.HOST, 0))
        return listener.getsockname()[1]


def fixture_service(name, code, directory, port=None):
    return dev.Service(
        name,
        Path(directory),
        (sys.executable, "-u", "-c", code),
        dict(os.environ),
        port or unused_port(),
        None,
    )


class PlanTests(unittest.TestCase):
    def test_local_admin_is_only_defaulted_for_the_api_and_can_be_disabled(self):
        def plan(arguments=(), inherited=None):
            return {
                item.name: item
                for item in dev.build_services(
                    dev.arguments(list(arguments)), inherited=inherited or {}
                )
            }

        default = plan()
        self.assertEqual(default["api"].env["AUTH_LOCAL_ADMIN"], "true")
        self.assertNotIn("AUTH_LOCAL_ADMIN", default["web"].env)
        self.assertNotIn("AUTH_LOCAL_ADMIN", default["ai"].env)
        inherited = {"AUTH_LOCAL_ADMIN": "false"}
        self.assertEqual(
            plan(inherited=inherited)["api"].env["AUTH_LOCAL_ADMIN"], "false"
        )
        self.assertEqual(inherited, {"AUTH_LOCAL_ADMIN": "false"})
        self.assertEqual(
            plan(["--no-local-admin"])["api"].env["AUTH_LOCAL_ADMIN"], "false"
        )
        self.assertEqual(
            plan(["--local-admin"], inherited)["api"].env["AUTH_LOCAL_ADMIN"], "true"
        )

    def test_profiles_start_ai_before_api_and_only_include_platform_services(self):
        with tempfile.TemporaryDirectory(prefix="platform plan ") as directory:
            root = Path(directory)
            services = dev.build_services(dev.arguments([]), root, {})
            self.assertEqual([item.name for item in services], ["ai", "api", "web"])
            api = next(item for item in services if item.name == "api")
            self.assertEqual(api.cwd, root / "services/lunar-api")
            self.assertEqual(api.argv[1:], ("-B", "-m", "lunar_api", "--no-reload"))
            self.assertEqual(api.identity, "lunar-api")
            for service in services:
                if service.name != "web":
                    self.assertEqual(
                        Path(service.argv[0]).parent.parent, service.cwd / ".venv"
                    )
                    self.assertEqual(
                        service.env["VIRTUAL_ENV"], str(service.cwd / ".venv")
                    )
            for profile in dev.PROFILES:
                plan = dev.build_services(
                    dev.arguments(["--profile", profile, "--no-web"]), root, {}
                )
                self.assertNotIn("web", [item.name for item in plan])
                self.assertEqual(sum(item.name == "api" for item in plan), 1)
            plan = dev.build_services(dev.arguments(["--profile", "studio"]), root, {})
            self.assertEqual([item.name for item in plan], ["ai", "api", "web"])
            self.assertEqual(set(dev.DEFAULT_PORTS), {"ai", "api", "web"})
            self.assertEqual(set(dev.PROJECTS), {"ai", "api"})

    def test_web_readiness_uses_its_own_identity_and_never_the_application_page(self):
        web = next(
            item for item in dev.build_services(dev.arguments([])) if item.name == "web"
        )
        self.assertEqual(web.health_path, "/__lunar_dev_health")
        self.assertEqual(web.identity, "lunar-web")

    def test_custom_ports_propagate_one_api_host_guard_ai_and_web_proxy(self):
        options = dev.arguments(
            [
                "--web-port",
                "5100",
                "--api-port",
                "8000",
                "--ai-port",
                "8200",
            ]
        )
        inherited = {
            "PORT": "9999",
            "AI_MODEL": "keep-model",
            "AI_GATEWAY_TENANT_KEY": "keep-private",
        }
        plan = {
            item.name: item for item in dev.build_services(options, inherited=inherited)
        }
        api, web = plan["api"].env, plan["web"].env
        self.assertEqual(api["PORT"], "8000")
        self.assertEqual(api["LUNAR_API_PORT"], "8000")
        self.assertEqual(api["FRONTEND_PORT"], "5100")
        self.assertEqual(api["LUNAR_FRONTEND_PORT"], "5100")
        self.assertEqual(api["LUNAR_AI_URL"], "http://127.0.0.1:8200")
        self.assertEqual(plan["ai"].env["LUNAR_AI_PORT"], "8200")
        self.assertEqual(plan["ai"].identity, "lunar-ai")
        self.assertEqual(web["LUNAR_API_PORT"], "8000")
        self.assertEqual(web["VITE_API_URL"], "/api")
        self.assertEqual(web["VITE_CORE_API_URL"], "/api")
        self.assertEqual(web["VITE_AI_EDITOR_ENDPOINT"], "/api/ai-editor/chat")
        self.assertEqual(web["VITE_AI_RETRIEVAL_ENDPOINT"], "/api/ai-editor/retrieval")
        self.assertEqual(
            web["VITE_AI_VALIDATION_ENDPOINT"], "/api/ai-editor/validation"
        )
        self.assertEqual(web["VITE_LEGAL_API_URL"], "/api/legal")
        self.assertNotIn("LEGAL_SEARCH_PORT", api)
        self.assertNotIn("BACKEND_PORT", api)
        self.assertTrue(
            all(item.env["AI_MODEL"] == "keep-model" for item in plan.values())
        )
        self.assertEqual(api["AI_GATEWAY_TENANT_KEY"], "keep-private")
        self.assertEqual(inherited["PORT"], "9999")

    def test_data_override_is_one_absolute_root_and_never_edits_configuration_or_data(
        self,
    ):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config, data = root / ".env", root / "old.sqlite3"
            config.write_text(
                "AI_MODEL=private-model\nDATA_DIR=existing\n", encoding="utf-8"
            )
            data.write_bytes(b"existing user data")
            inherited = {"DATA_DIR": "existing-data"}
            original = dev.build_services(dev.arguments([]), root, inherited)
            self.assertEqual(
                next(item for item in original if item.name == "api").env["DATA_DIR"],
                "existing-data",
            )
            location = root / "private isolated data"
            plan = {
                item.name: item
                for item in dev.build_services(
                    dev.arguments(["--data-root", str(location)]), root, {}
                )
            }
            self.assertEqual(
                Path(plan["api"].env["DATA_DIR"]).resolve(), location.resolve()
            )
            self.assertNotIn("DATA_DIR", plan["ai"].env)
            self.assertFalse(
                location.exists(), "Planning must not create or migrate module data"
            )
            self.assertEqual(data.read_bytes(), b"existing user data")
            self.assertIn("private-model", config.read_text(encoding="utf-8"))
            self.assertEqual(inherited, {"DATA_DIR": "existing-data"})

    def test_invalid_port_timeout_and_relative_data_are_rejected(self):
        for arguments in (
            ["--web-port", "0"],
            ["--api-port", "65536"],
            ["--ai-port", "x"],
            ["--startup-timeout", "nan"],
            ["--startup-timeout", "inf"],
            ["--shutdown-timeout", "0"],
            ["--data-root", "relative-data"],
        ):
            with (
                self.subTest(arguments=arguments),
                redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit),
            ):
                dev.arguments(arguments)

    def test_duplicate_and_occupied_ports_fail_before_any_process_or_dependency_probe(
        self,
    ):
        with tempfile.TemporaryDirectory() as directory:
            first = fixture_service("first", "", directory)
            same = fixture_service("same", "", directory, first.port)
            with (
                patch.object(dev.subprocess, "run") as probe,
                self.assertRaisesRegex(dev.LaunchError, "both"),
            ):
                dev.preflight([first, same])
            probe.assert_not_called()
            with socket.socket() as owner:
                owner.bind((dev.HOST, 0))
                owner.listen()
                occupied = fixture_service(
                    "occupied", "", directory, owner.getsockname()[1]
                )
                with (
                    patch.object(dev.subprocess, "run") as probe,
                    self.assertRaisesRegex(
                        dev.LaunchError, "no existing process was stopped"
                    ),
                ):
                    dev.preflight([occupied])
                probe.assert_not_called()
                with socket.create_connection(owner.getsockname(), timeout=1):
                    pass


class ProcessTests(unittest.TestCase):
    def test_web_readiness_is_independent_of_homepage_and_rejects_invalid_responses(
        self,
    ):
        paths = []
        payload = {"status": "ok", "service": "lunar-web"}
        status, content_type = 200, "application/json; charset=utf-8"

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                paths.append(self.path)
                if self.path != dev.WEB_HEALTH_PATH:
                    self.send_response(503)
                    self.end_headers()
                    return
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.end_headers()
                self.wfile.write(json.dumps(payload).encode())

            def log_message(self, *_):
                pass

        server = ThreadingHTTPServer((dev.HOST, 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        web = dev.Service(
            "web",
            Path.cwd(),
            (),
            {},
            server.server_port,
            dev.WEB_HEALTH_PATH,
            "lunar-web",
        )
        try:
            self.assertTrue(
                dev.ready(web), "The application page need not be compiled yet"
            )
            payload["service"] = "different-server"
            self.assertFalse(dev.ready(web))
            payload["service"] = "lunar-web"
            content_type = "text/html"
            self.assertFalse(
                dev.ready(web), "The SPA fallback must not count as readiness"
            )
            content_type = "application/json"
            status = 503
            self.assertFalse(dev.ready(web))
            status = 200
            payload = []
            self.assertFalse(dev.ready(web))
            self.assertEqual(paths, [dev.WEB_HEALTH_PATH] * 5)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
        self.assertFalse(
            dev.ready(web), "A closed listener must not count as readiness"
        )

    def test_http_readiness_checks_only_health_and_validates_service_identity(self):
        payload = {
            "status": "ok",
            "service": "legal-search",
            "model": {"configured": False},
        }
        paths = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                paths.append(self.path)
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(payload).encode())

            def log_message(self, *_):
                pass

        server = ThreadingHTTPServer((dev.HOST, 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        service = dev.Service(
            "legal", Path.cwd(), (), {}, server.server_port, "/health", "legal-search"
        )
        try:
            self.assertTrue(dev.ready(service), "Model configuration is not liveness")
            payload["service"] = "different-service"
            self.assertFalse(dev.ready(service))
            payload = []
            self.assertFalse(dev.ready(service))
            self.assertEqual(paths, ["/health", "/health", "/health"])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    def test_smoke_readiness_starts_and_cleans_only_owned_process(self):
        with tempfile.TemporaryDirectory() as directory:
            port = unused_port()
            code = f"import socket,time; s=socket.socket(); s.bind(('127.0.0.1',{port})); s.listen(); time.sleep(60)"
            service = fixture_service("controlled", code, directory, port)
            logs = []
            dev.supervise(
                [service],
                startup_timeout=10,
                shutdown_timeout=0.1,
                smoke=True,
                emit=logs.append,
            )
            self.assertTrue(any("TCP ready" in line for line in logs))
            with socket.socket() as listener:
                listener.bind((dev.HOST, port))

    def test_child_start_or_runtime_failure_cleans_previously_owned_sibling(self):
        with tempfile.TemporaryDirectory() as directory:
            first = fixture_service(
                "survivor", "import time; time.sleep(60)", directory
            )
            failing = fixture_service("failure", "raise SystemExit(7)", directory)
            children = []
            original = dev.ManagedChild

            def record(*args, **kwargs):
                child = original(*args, **kwargs)
                children.append(child)
                return child

            with (
                patch.object(dev, "ManagedChild", side_effect=record),
                self.assertRaisesRegex(dev.LaunchError, "exited unexpectedly"),
            ):
                dev.supervise([first, failing], 10, 0.1, emit=lambda _: None)
            self.assertTrue(all(child.process.poll() is not None for child in children))
            missing = dev.Service(
                "missing",
                Path(directory),
                (str(Path(directory) / "missing-executable"),),
                dict(os.environ),
                unused_port(),
                None,
            )
            children.clear()
            with (
                patch.object(dev, "ManagedChild", side_effect=record),
                self.assertRaises(OSError),
            ):
                dev.supervise([first, missing], 10, 0.1, emit=lambda _: None)
            self.assertIsNotNone(children[0].process.poll())

    def test_startup_timeout_cleans_running_child(self):
        with tempfile.TemporaryDirectory() as directory:
            service = fixture_service(
                "never-ready", "import time; time.sleep(60)", directory
            )
            with self.assertRaisesRegex(dev.LaunchError, "Startup timed out"):
                dev.supervise([service], 0.2, 0.1, emit=lambda _: None)

    def test_forced_cleanup_includes_descendant_after_root_exits_and_preserves_unowned_process(
        self,
    ):
        with tempfile.TemporaryDirectory() as directory:
            pid_path = Path(directory) / "grandchild.pid"
            port = unused_port()
            child_code = (
                "import signal,socket,time; signal.signal(signal.SIGTERM,signal.SIG_IGN); "
                + (
                    "signal.signal(signal.SIGBREAK,signal.SIG_IGN); "
                    if os.name == "nt"
                    else ""
                )
                + f"s=socket.socket(); s.bind(('127.0.0.1',{port})); s.listen(); time.sleep(60)"
            )
            root_code = f"import subprocess,sys,pathlib; p=subprocess.Popen([sys.executable,'-c',{child_code!r}]); pathlib.Path({str(pid_path)!r}).write_text(str(p.pid))"
            service = fixture_service("owned-tree", root_code, directory, port)
            child = dev.ManagedChild(service, lambda _: None)
            outsider = subprocess.Popen(
                [sys.executable, "-c", "import time; time.sleep(60)"],
                **dev.hidden_window(),
            )
            handle = None
            try:
                self.assertEqual(child.process.wait(timeout=5), 0)
                descendant = int(pid_path.read_text())
                deadline = time.monotonic() + 10
                while not dev.ready(service) and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertTrue(
                    dev.ready(service),
                    "The owned descendant must have actually started",
                )
                if os.name == "nt":
                    from ctypes import wintypes

                    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
                    kernel.OpenProcess.argtypes, kernel.OpenProcess.restype = (
                        [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD],
                        wintypes.HANDLE,
                    )
                    (
                        kernel.WaitForSingleObject.argtypes,
                        kernel.WaitForSingleObject.restype,
                    ) = [wintypes.HANDLE, wintypes.DWORD], wintypes.DWORD
                    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
                    handle = kernel.OpenProcess(0x00100000, False, descendant)
                    self.assertTrue(handle)
                child.stop(0.1)
                if os.name == "nt":
                    self.assertEqual(kernel.WaitForSingleObject(handle, 5000), 0)
                deadline = time.monotonic() + 5
                while dev.ready(service) and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertFalse(
                    dev.ready(service),
                    "The descendant socket must close with the owned job/group",
                )
                self.assertIsNone(
                    outsider.poll(),
                    "Cleanup must never target an unowned same-name interpreter",
                )
            finally:
                child.stop(0.1)
                if handle:
                    kernel.CloseHandle(handle)
                outsider.terminate()
                outsider.wait(timeout=5)


class StartupOrderTests(unittest.TestCase):
    def run_startup(
        self, names, children, events, probe, *, clock=None, pause=None, timeout=1
    ):
        clock = [0.0] if clock is None else clock

        def launch(service, _emit):
            process = SimpleNamespace(pid=len(children) + 1, returncode=None)
            process.poll = lambda: process.returncode

            def stop(_timeout):
                events.append(("stop", service.name))
                process.returncode = 0

            child = SimpleNamespace(service=service, process=process, stop=stop)
            children[service.name] = child
            events.append(("start", service.name))
            return child

        def sleep(seconds):
            if pause is None:
                clock[0] += seconds
            else:
                pause(seconds)

        services = [
            dev.Service(name, Path.cwd(), (), {}, 10000 + index, None)
            for index, name in enumerate(names)
        ]
        with (
            patch.object(dev, "ManagedChild", side_effect=launch),
            patch.object(dev, "ready", side_effect=probe),
            patch.object(dev.time, "monotonic", side_effect=lambda: clock[0]),
            patch.object(dev.time, "sleep", side_effect=sleep),
        ):
            dev.supervise(services, timeout, 0.1, smoke=True, emit=lambda _: None)

    def test_backends_start_together_and_web_waits_for_both_health_checks(self):
        children, events, healthy = {}, [], set()
        gates = {"api": False, "ai": False}
        clock = [0.0]

        def probe(service):
            self.assertTrue({"api", "ai"} <= children.keys())
            if service.name == "web":
                self.assertEqual(healthy, {"api", "ai"})
                return True
            if gates[service.name]:
                healthy.add(service.name)
                events.append(("healthy", service.name))
                return True
            self.assertNotIn("web", children)
            return False

        def advance(seconds):
            clock[0] += seconds
            gates["ai" if gates["api"] else "api"] = True

        self.run_startup(
            ["web", "api", "ai"],
            children,
            events,
            probe,
            clock=clock,
            pause=advance,
        )
        for name in ("api", "ai"):
            self.assertLess(
                events.index(("healthy", name)), events.index(("start", "web"))
            )
        self.assertEqual(
            {name for action, name in events if action == "stop"}, set(children)
        )

    def test_backend_failure_or_timeout_never_starts_web_and_cleans_backends(self):
        for failure in (False, True):
            with self.subTest(failure=failure):
                children, events = {}, []

                def probe(service, failure=failure, children=children):
                    if failure and service.name == "api":
                        children["api"].process.returncode = 7
                    return False

                reason = "api exited unexpectedly" if failure else "Startup timed out"
                with self.assertRaisesRegex(dev.LaunchError, reason):
                    self.run_startup(
                        ["web", "api", "ai"],
                        children,
                        events,
                        probe,
                        timeout=0.2,
                    )
                self.assertNotIn("web", children)
                self.assertEqual(
                    {name for action, name in events if action == "stop"},
                    {"api", "ai"},
                )

    def test_failure_during_web_warmup_cleans_web_and_all_backends(self):
        for failing in ("web", "api"):
            with self.subTest(failing=failing):
                children, events = {}, []

                def probe(service, failing=failing, children=children):
                    if service.name == "web":
                        children[failing].process.returncode = 7
                        return False
                    return True

                with self.assertRaisesRegex(
                    dev.LaunchError, failing + " exited unexpectedly"
                ):
                    self.run_startup(["api", "ai", "web"], children, events, probe)
                self.assertIn("web", children)
                self.assertEqual(
                    {name for action, name in events if action == "stop"},
                    {"api", "ai", "web"},
                )

    def test_web_warmup_uses_remaining_startup_budget(self):
        children, events, clock = {}, [], [0.0]

        def probe(service):
            return service.name != "web" and clock[0] >= 8

        def advance(_seconds):
            clock[0] = 8.0 if clock[0] < 8 else clock[0] + 1

        with self.assertRaisesRegex(dev.LaunchError, "Startup timed out: web"):
            self.run_startup(
                ["api", "ai", "web"],
                children,
                events,
                probe,
                clock=clock,
                pause=advance,
                timeout=10,
            )
        self.assertIn("web", children)
        self.assertLessEqual(
            clock[0], 10, "Web startup must not reset the total deadline"
        )
        self.assertEqual(
            {name for action, name in events if action == "stop"},
            {"api", "ai", "web"},
        )

    def test_web_only_configuration_starts_without_a_backend(self):
        children, events = {}, []
        self.run_startup(["web"], children, events, lambda _service: True)
        self.assertEqual(events, [("start", "web"), ("stop", "web")])


class LocalPostgresStartupTests(unittest.TestCase):
    def test_no_local_state_or_remote_selection_never_starts_a_database(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            api = fixture_service("api", "pass", directory)
            with patch.object(dev.subprocess, "run") as run:
                dev.ensure_project_database([api], root)
            run.assert_not_called()
            state = root / "data/postgres/connection.json"
            state.parent.mkdir(parents=True)
            state.write_text("{}")
            with patch.object(
                dev.subprocess, "run", return_value=subprocess.CompletedProcess([], 3)
            ) as run:
                dev.ensure_project_database([api], root)
            self.assertEqual(run.call_count, 1)

    def test_selected_project_database_starts_before_application_processes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state = root / "data/postgres/connection.json"
            state.parent.mkdir(parents=True)
            state.write_text("{}")
            api = fixture_service("api", "pass", directory)
            with patch.object(
                dev.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)
            ) as run:
                dev.ensure_project_database([api], root)
            self.assertEqual(run.call_count, 2)
            self.assertEqual(run.call_args_list[0].args[0][0], api.argv[0])
            self.assertEqual(
                run.call_args_list[1].args[0][-2:],
                [
                    str(root / "scripts/postgres.py"),
                    "start",
                ],
            )


if __name__ == "__main__":
    unittest.main()
