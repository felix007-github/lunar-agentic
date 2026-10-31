"""Import whitelisted runtime settings, preserving an existing target .env.

Values and credentials are never printed. The new vector collection and data
directory remain separate from the legacy service.
"""

import argparse
from pathlib import Path

from dotenv import dotenv_values, set_key

ROOT = Path(__file__).resolve().parents[1]
FIELDS = {
    "HOST",
    "CORS_ORIGINS",
    "CORE_SERVICE_BASE_URL",
    "AI_PROVIDER",
    "AI_GATEWAY_ENDPOINT",
    "AI_GATEWAY_TENANT_KEY",
    "AI_MODEL",
    "AI_TIMEOUT_MS",
    "AI_MAX_RETRIES",
    "RETRIEVAL_PROVIDER",
    "AI_EMBEDDING_PROVIDER",
    "AI_EMBEDDING_ENDPOINT",
    "AI_EMBEDDING_API_KEY",
    "AI_EMBEDDING_MODEL",
    "AI_EMBEDDING_TIMEOUT_MS",
    "AI_EMBEDDING_MAX_RETRIES",
    "AI_EMBEDDING_BATCH_SIZE",
    "QDRANT_URL",
    "QDRANT_API_KEY",
    "QDRANT_TIMEOUT_MS",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Write only missing target settings")
    args = parser.parse_args()
    source, target = ROOT.parent / "ai-service/.env", ROOT / ".env"
    if not source.is_file():
        parser.error("Legacy .env is missing; configure this service from .env.example instead.")
    previous = dotenv_values(target) if target.is_file() else {}
    inherited = dotenv_values(source)
    selected = {
        name: value
        for name, value in inherited.items()
        if name in FIELDS and value is not None and name not in previous
    }
    for name, value in {
        "PORT": "8001",
        "DATA_DIR": "data",
        "QDRANT_COLLECTION": "lunar_orchestrator_chunks",
    }.items():
        if name not in previous:
            selected[name] = value
    if args.apply:
        target.touch(exist_ok=True)
        for name, value in selected.items():
            set_key(target, name, value, quote_mode="always")
    print(("Imported " if args.apply else "Would import ") + ", ".join(sorted(selected)))
    print("Values are hidden. Existing target settings were preserved.")


if __name__ == "__main__":
    main()
