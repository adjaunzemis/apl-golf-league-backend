"""Domain errors, raised by repositories and services (#302).

They carry an HTTP status, so the global handler in app/exception_handlers.py
can turn them into a response with the same body as HTTPException:
`{"detail": "<message>"}`. Repositories and services never import FastAPI.
"""

from typing import ClassVar


class AppError(Exception):
    """Base class: an error the client caused, with a message for them."""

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


class NotAcceptableError(AppError):
    """The record's state doesn't allow the change (406), e.g. a locked
    tournament or a match whose rounds were already submitted.

    406 is kept from the original endpoints for API compatibility; 409 would
    fit better.
    """

    status_code = 406


class UnprocessableError(AppError):
    """The request names records that are in the wrong state for it (422), e.g.
    a golfer who isn't on the round.

    422 is kept from the original endpoints for API compatibility.
    """

    status_code = 422
