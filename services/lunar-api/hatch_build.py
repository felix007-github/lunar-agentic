"""Bundle canonical wire contracts without repository-relative runtime dependencies."""

import runpy
from pathlib import Path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class CustomBuildHook(BuildHookInterface):
    def initialize(self, version, build_data):
        root = Path(self.root)
        sync = runpy.run_path(str(root / "scripts/sync_public_contracts.py"))
        sync["sync_contracts"](root)
        if self.target_name == "sdist":
            source = sync["contract_root"](root)
            build_data["force_include"][str(source)] = "contracts/lunar-ai-edit-v1"
            runs = source.parent / "agent-run-v1"
            if runs.is_dir():
                build_data["force_include"][str(runs)] = "contracts/agent-run-v1"
            evaluations = source.parent / "agent-evaluation-v1"
            if evaluations.is_dir():
                build_data["force_include"][str(evaluations)] = "contracts/agent-evaluation-v1"
