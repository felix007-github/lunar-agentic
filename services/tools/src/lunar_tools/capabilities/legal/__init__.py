"""Read-only legal document capabilities without an agent or transport runtime."""

from .catalog import DocumentCatalog, documents, literal_query
from .errors import CatalogError, CatalogValidationError, DocumentNotFoundError
from .fingerprint import LEGAL_CONTRACT, implementation_fingerprint

__all__ = [
    "LEGAL_CONTRACT",
    "CatalogError",
    "CatalogValidationError",
    "DocumentCatalog",
    "DocumentNotFoundError",
    "documents",
    "implementation_fingerprint",
    "literal_query",
]
