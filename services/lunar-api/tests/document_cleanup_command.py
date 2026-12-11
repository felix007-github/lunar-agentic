"""Load the repository maintenance script once, including from an API source archive."""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType


def _load_command() -> ModuleType:
    name = "_lunar_document_cleanup"
    if name in sys.modules:
        return sys.modules[name]
    script = next(
        (
            directory / "scripts" / "document_cleanup.py"
            for directory in Path(__file__).resolve().parents
            if (directory / "scripts" / "document_cleanup.py").is_file()
        ),
        None,
    )
    if script is None:
        raise FileNotFoundError("Cannot locate scripts/document_cleanup.py")
    spec = importlib.util.spec_from_file_location(name, script)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load maintenance command: {script}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    return module


document_cleanup = _load_command()
