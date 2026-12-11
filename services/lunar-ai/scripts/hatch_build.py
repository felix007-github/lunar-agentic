"""Hatch build hook: bundle canonical wire contracts for standalone AI packages."""

import runpy
from pathlib import Path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class CustomBuildHook(BuildHookInterface):
    def initialize(self, version, build_data):
        root = Path(self.root).resolve()
        script = next(
            (
                parent / "scripts/sync_public_contracts.py"
                for parent in (root, *root.parents)
                if (parent / "scripts/sync_public_contracts.py").is_file()
            ),
            None,
        )
        if script is None:
            raise FileNotFoundError(
                "Cannot locate the root scripts/sync_public_contracts.py command"
            )
        sync = runpy.run_path(str(script))
        sync["sync_contracts"](root)
        if self.target_name == "sdist":
            build_data["force_include"][str(script)] = "scripts/sync_public_contracts.py"
            source = sync["contract_root"](root)
            build_data["force_include"][str(source)] = "contracts/lunar-ai-edit-v1"
            runs = source.parent / "agent-run-v1"
            if runs.is_dir():
                build_data["force_include"][str(runs)] = "contracts/agent-run-v1"
