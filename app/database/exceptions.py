class NotFoundError(LookupError):
    """A record referenced by id does not exist.

    Raised by repository functions that work on several records at once (for
    example nested upserts), where returning None can't say which record was
    missing. The message names the record, e.g. "Track (id=5) not found".
    """
