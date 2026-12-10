"""Shared, safe error types for provider and pipeline boundaries."""


class SourceFetchError(RuntimeError):
    """A provider request or response could not be used safely."""
