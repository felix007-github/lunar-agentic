"""Hatch build hook: include test contracts and maintenance scripts in API source archives."""

from pathlib import Path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class CustomBuildHook(BuildHookInterface):
    def initialize(self, version, build_data):
        if self.target_name != "sdist":
            return
        root = Path(self.root).resolve()
        markers = {"lunar-ai-edit-v1": "contract.json", "agent-run-v1": "run.schema.json"}
        for name, marker in markers.items():
            source = next(
                (
                    parent / "contracts" / name
                    for parent in (root, *root.parents)
                    if (parent / "contracts" / name / marker).is_file()
                ),
                None,
            )
            if source is None:
                raise FileNotFoundError(f"Cannot locate canonical contracts/{name}")
            build_data["force_include"][str(source)] = f"contracts/{name}"
        for name in ("document_cleanup.py", "sync_public_contracts.py"):
            script = next(
                (
                    parent / "scripts" / name
                    for parent in (root, *root.parents)
                    if (parent / "scripts" / name).is_file()
                ),
                None,
            )
            if script is None:
                raise FileNotFoundError(f"Cannot locate the root scripts/{name} command")
            build_data["force_include"][str(script)] = f"scripts/{name}"
