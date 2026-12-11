"""Assistant attachment queries exposed to the HTTP layer."""

from .search.attachment import attachment_ordinal, attachments_for

__all__ = ["attachment_ordinal", "attachments_for"]
