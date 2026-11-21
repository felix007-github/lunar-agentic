"""Domain failures independent of HTTP and MCP error protocols."""


class CatalogError(Exception):
    """A safe explanation of a document catalog failure."""


class CatalogValidationError(CatalogError):
    """Catalog arguments are invalid."""


class DocumentNotFoundError(CatalogError):
    """The requested identifier is absent from this catalog."""
