"""Stable service paths shared by configuration, storage and evaluation."""
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
SERVICE_ROOT = PACKAGE_ROOT.parent.parent
