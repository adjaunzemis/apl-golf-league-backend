"""Maps domain errors (app/exceptions.py) to HTTP responses (#302)."""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.exceptions import AppError


async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
    # Same body as HTTPException, so clients see no difference
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, handle_app_error)
