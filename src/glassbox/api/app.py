"""Build the FastAPI app."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI
from fastapi.openapi.utils import get_openapi

from glassbox.api import problems
from glassbox.api.accounts import router as accounts
from glassbox.api.applications import router as applications
from glassbox.api.audits import router as audits
from glassbox.api.auth import router as auth
from glassbox.api.contests import router as contests
from glassbox.api.explanations import router as explanations
from glassbox.api.health import router as health
from glassbox.api.model_view import router as model
from glassbox.api.operations import router as operations
from glassbox.api.oversight import router as oversight
from glassbox.api.permissions import authorize
from glassbox.api.reviews import router as reviews
from glassbox.api.service import open_service
from glassbox.api.staff import router as staff


def create_app(configs: Path = Path("configs")) -> FastAPI:
    """Create the app. Settings, bundle and database are opened when it starts, not before."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        with open_service(configs) as service:
            app.state.service = service
            yield

    app = FastAPI(
        title="Glassbox Credit", version="1", lifespan=lifespan, dependencies=[Depends(authorize)]
    )
    app.include_router(accounts)
    app.include_router(applications)
    app.include_router(auth)
    app.include_router(explanations)
    app.include_router(health)
    app.include_router(contests)
    app.include_router(reviews)
    app.include_router(audits)
    app.include_router(model)
    app.include_router(operations)
    app.include_router(oversight)
    app.include_router(staff)
    problems.install(app)

    def openapi() -> dict[str, Any]:
        if app.openapi_schema is None:
            schema = get_openapi(title=app.title, version=app.version, routes=app.routes)
            app.openapi_schema = _with_real_errors(schema)
        return app.openapi_schema

    app.openapi = openapi  # type: ignore[method-assign]
    return app


def _with_real_errors(schema: dict[str, Any]) -> dict[str, Any]:
    """Describe the errors as they are sent.

    FastAPI describes every answer as `application/json`, but errors have a type of their own. It
    also adds a 422 in its own format to every operation with a parameter that does not list one.
    """
    for name in ("HTTPValidationError", "ValidationError"):
        schema["components"]["schemas"].pop(name, None)
    for path in schema["paths"].values():
        for operation in path.values():
            if "HTTPValidationError" in str(operation["responses"].get("422")):
                del operation["responses"]["422"]
            for status, answer in operation["responses"].items():
                if status >= "400":
                    answer["content"] = {problems.MEDIA_TYPE: answer["content"]["application/json"]}
    return schema
