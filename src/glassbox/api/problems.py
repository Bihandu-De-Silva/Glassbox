"""Error answers in the format of RFC 9457, with a stable `code` for programs to act on."""

import logging
from collections.abc import Mapping, Sequence
from http import HTTPStatus

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from starlette.exceptions import HTTPException

MEDIA_TYPE = "application/problem+json"

logger = logging.getLogger(__name__)


class FieldProblem(BaseModel):
    """What is wrong with one field. It never repeats the value."""

    model_config = ConfigDict(extra="forbid")

    field: str
    code: str
    detail: str


class Problem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: str = Field(description="Always `about:blank`; `code` says what happened")
    title: str
    status: int
    code: str = Field(description="Stable name of the problem")
    detail: str = Field(description="What happened, for a person to read")
    errors: list[FieldProblem] = Field(description="Empty unless single fields are wrong")


class ProblemError(Exception):
    """Ends a request with this answer."""

    def __init__(
        self,
        status: HTTPStatus,
        code: str,
        detail: str,
        errors: Sequence[FieldProblem] = (),
        headers: Mapping[str, str] | None = None,
        extra: Mapping[str, object] | None = None,
    ) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.detail = detail
        self.errors = errors
        self.headers = headers
        self.extra = extra or {}  # Further members, which RFC 9457 allows


def invalid_request(errors: Sequence[FieldProblem]) -> ProblemError:
    return ProblemError(
        HTTPStatus.UNPROCESSABLE_ENTITY,
        "invalid_request",
        "Some fields are missing or wrong. Nothing was stored.",
        errors,
    )


def install(app: FastAPI) -> None:
    """Answer every error of the app as a problem."""

    @app.exception_handler(ProblemError)
    def problem(_: Request, error: ProblemError) -> Response:
        return _respond(error, error.headers)

    @app.exception_handler(RequestValidationError)
    def invalid(_: Request, error: RequestValidationError) -> Response:
        return _respond(invalid_request([_field_problem(entry) for entry in error.errors()]))

    @app.exception_handler(HTTPException)
    def http(_: Request, error: HTTPException) -> Response:
        status = HTTPStatus(error.status_code)
        code = status.phrase.lower().replace(" ", "_")
        return _respond(ProblemError(status, code, error.detail), error.headers)

    @app.exception_handler(PoolTimeoutError)
    @app.exception_handler(DBAPIError)
    def database(_: Request, error: DBAPIError | PoolTimeoutError) -> Response:
        # `orig` is the message of the database, without the statement and its values.
        logger.error("database unavailable: %s", getattr(error, "orig", "no free connection"))
        detail = "The service cannot reach its database. Nothing was stored. Try again later."
        status = HTTPStatus.SERVICE_UNAVAILABLE
        return _respond(ProblemError(status, "database_unavailable", detail))

    # A broken rule of the database is a fault of the service, and trying again will not help.
    @app.exception_handler(IntegrityError)
    @app.exception_handler(Exception)
    def unexpected(_: Request, error: Exception) -> Response:
        if isinstance(error, IntegrityError):  # The server logs every other exception itself.
            logger.error("the database refused a write: %s", error.orig)
        detail = "Something went wrong in the service."
        return _respond(ProblemError(HTTPStatus.INTERNAL_SERVER_ERROR, "internal_error", detail))


def _respond(error: ProblemError, headers: Mapping[str, str] | None = None) -> Response:
    content = Problem(
        type="about:blank",
        title=error.status.phrase,
        status=error.status,
        code=error.code,
        detail=error.detail,
        errors=list(error.errors),
    )
    return JSONResponse(content.model_dump() | dict(error.extra), error.status, headers, MEDIA_TYPE)


def _field_problem(entry: Mapping[str, object]) -> FieldProblem:
    """Keep the place, the code and the message, and leave out the value that was sent."""
    code = str(entry["type"])
    location = entry["loc"]
    path = location[1:] if isinstance(location, tuple) else ()  # Without "body" or "header"
    # For text that is not JSON, the place is a character position and not a field.
    field = "body" if code == "json_invalid" else ".".join(map(str, path)) or "body"
    return FieldProblem(field=field, code=code, detail=str(entry["msg"]))
