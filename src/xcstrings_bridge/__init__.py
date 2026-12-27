"""xcstrings-bridge: canonicalize Xcode .xcstrings catalogs and compile Android XML resources."""

__all__ = ["CatalogError", "__version__"]

__version__ = "0.1.0"


class CatalogError(Exception):
    """Raised when a String Catalog entry or format string violates bridge rules."""
