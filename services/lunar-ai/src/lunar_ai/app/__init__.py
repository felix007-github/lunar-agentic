"""Public application factory for the internal AI service."""

from .bootstrap import create_app
from .components import Context

__all__ = ["Context", "create_app"]
