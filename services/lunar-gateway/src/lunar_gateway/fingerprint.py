import hashlib
import json
from importlib.metadata import version
from pathlib import Path


def implementation_fingerprint() -> str:
    directory = Path(__file__).parent
    value = {
        "version": version("lunar-gateway"),
        "dependencies": {name: version(name) for name in ("httpx", "python-dotenv")},
        "sources": {
            path.name: hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            for path in sorted(directory.glob("*.py"))
        },
    }
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
