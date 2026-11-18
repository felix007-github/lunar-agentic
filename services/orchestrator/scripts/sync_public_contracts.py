"""Copy canonical AI wire schemas into the independently deployable Python package."""

import argparse
from pathlib import Path

PUBLIC_SCHEMAS = (
    "edit_request",
    "edit_response",
    "provider_result",
    "proposal",
    "exchange",
    "node_reference",
    "node_operation",
)


def contract_root(service_root: Path) -> Path:
    # Source distributions carry their own copy; repository checkouts use the root contract.
    candidates = (
        service_root / "contracts/lunar-ai-edit-v1",
        service_root.parent.parent / "contracts/lunar-ai-edit-v1",
    )
    for candidate in candidates:
        if (candidate / "contract.json").is_file():
            return candidate
    raise FileNotFoundError("Cannot locate the canonical contracts/lunar-ai-edit-v1 directory")


def sync_contracts(service_root: Path, *, check: bool = False) -> None:
    source = contract_root(service_root) / "schemas"
    target = service_root / "src/orchestrator/schemas/contracts"
    stale = []
    for name in PUBLIC_SCHEMAS:
        filename = f"{name}.json"
        content = (source / filename).read_bytes()
        destination = target / filename
        if not destination.is_file() or destination.read_bytes() != content:
            stale.append(filename)
            if not check:
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(content)
    if check and stale:
        raise ValueError(
            f"Stale bundled contracts: {', '.join(stale)}. "
            "Run python scripts/sync_public_contracts.py."
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Fail on stale bundled schemas")
    args = parser.parse_args()
    sync_contracts(Path(__file__).resolve().parents[1], check=args.check)
    print("Public AI contracts are in sync.")


if __name__ == "__main__":
    main()
