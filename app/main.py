import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import inspect
from starlette.exceptions import HTTPException as StarletteHTTPException

from .database import engine

# Ensure app loggers (app.main, app.auth, ...) are visible at INFO. Uvicorn
# configures its own loggers separately, so this only affects our messages.
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Schema is managed by Alembic. Just report which tables are present so a
    # missing migration shows up loudly at startup instead of as a 500 later.
    tables = sorted(inspect(engine).get_table_names())
    logger.info("Tables present: %s", tables)

    if os.getenv("API_KEY"):
        logger.info("API key auth enabled")
    else:
        logger.warning(
            "API_KEY env var not set — write endpoints are unauthenticated. "
            "Set API_KEY before production use."
        )
    yield


app = FastAPI(title="Library Lending System", version="1.0.0", lifespan=lifespan)


_STATUS_CODE_TO_ERROR_CODE = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    409: "conflict",
    422: "validation_error",
    500: "internal_error",
}


def _error_body(status_code: int, message: str, details=None, code: str | None = None) -> dict:
    body = {
        "error": {
            "code": code or _STATUS_CODE_TO_ERROR_CODE.get(status_code, "error"),
            "message": message,
        }
    }
    if details is not None:
        body["error"]["details"] = details
    return body


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    detail = exc.detail
    code: str | None = None
    if isinstance(detail, dict):
        message = detail.get("message") or detail.get("detail") or str(detail)
        code = detail.get("code")
    else:
        message = str(detail)
    return JSONResponse(
        status_code=exc.status_code,
        content=_error_body(exc.status_code, message, code=code),
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    return JSONResponse(
        status_code=422,
        content=_error_body(422, "Validation failed", details=jsonable_encoder(exc.errors())),
    )


from .routers import (  # noqa: E402
    authors,
    books,
    categories,
    health,
    loans,
    members,
    reports,
)

app.include_router(health.router, prefix="/api/v1")
app.include_router(books.router, prefix="/api/v1")
app.include_router(members.router, prefix="/api/v1")
app.include_router(authors.router, prefix="/api/v1")
app.include_router(categories.router, prefix="/api/v1")
app.include_router(loans.router, prefix="/api/v1")
app.include_router(reports.router, prefix="/api/v1")
