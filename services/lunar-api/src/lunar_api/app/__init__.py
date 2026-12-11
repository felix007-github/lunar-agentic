"""Public factories for the platform and its tenant applications."""

from .bootstrap import create_app, create_user_app

__all__ = ["create_app", "create_user_app"]
