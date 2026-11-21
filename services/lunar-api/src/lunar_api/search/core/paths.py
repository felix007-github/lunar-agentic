"""Explicit module paths under the unified Lunar API project."""
from pathlib import Path
from lunar_api.config import PROJECT_ROOT

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
SERVICE_ROOT = PROJECT_ROOT
