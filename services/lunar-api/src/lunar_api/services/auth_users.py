"""User permission policies exposed to the HTTP layer."""

from .auth.users import can_edit_documents

__all__ = ["can_edit_documents"]
