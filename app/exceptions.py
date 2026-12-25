"""Domain errors, raised by repositories and services (#302).

They carry an HTTP status, so the global handler in app/exception_handlers.py
can turn them into a response with the same body as HTTPException:
`{"detail": "<message>"}`. Repositories and services never import FastAPI.
"""

from typing import ClassVar


class AppError(Exception):
    """Base class: an error with a status and a message for the client.

    Mostly errors the client caused (4xx); the 5xx ones below are for outside
    services the request depends on.
    """

    status_code: ClassVar[int] = 400

    def __init__(self, detail: str):
        super().__init__(detail)
        self.detail = detail


class ForbiddenError(AppError):
    """The user may not do this (403); a login with more rights might."""

    status_code = 403


class NotFoundError(AppError, LookupError):
    """A record referenced by id does not exist (404).

    The message names the record, e.g. "Track (id=5) not found".
    """

    status_code = 404


class ValidationError(AppError, ValueError):
    """The request is well-formed but breaks a business rule (400)."""

    status_code = 400


class ConflictError(AppError):
    """The request conflicts with existing data, e.g. a duplicate name (409)."""

    status_code = 409


class UpstreamServiceError(AppError):
    """An outside service the request needs (e.g. PayPal) failed or refused (502)."""

    status_code = 502


class ServiceUnavailableError(AppError):
    """A feature this server isn't set up for, e.g. no PayPal credentials (503)."""

    status_code = 503
