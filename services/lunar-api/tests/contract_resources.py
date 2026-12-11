"""Locate canonical fixtures in a checkout or the API's standalone source distribution."""

from pathlib import Path

_MARKERS = {
    "lunar-ai-edit-v1": "contract.json",
    "agent-run-v1": "run.schema.json",
}


def contract_directory(name: str) -> Path:
    marker = _MARKERS[name]
    service_root = Path(__file__).resolve().parents[1]
    for parent in (service_root, *service_root.parents):
        candidate = parent / "contracts" / name
        if (candidate / marker).is_file():
            return candidate
    raise FileNotFoundError(f"Cannot locate canonical test contract {name}")
