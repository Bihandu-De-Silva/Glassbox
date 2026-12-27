"""Build the FastAPI app."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi

from glassbox.api import problems
from glassbox.api.applications import router as applications
from glassbox.api.service import open_service


def create_app(configs: Path = Path("configs")) -> FastAPI:
    """Create the app. Settings, bundle and database are opened when it starts, not before."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        with open_service(configs) as service:
            app.state.service = service
            yield

    app = FastAPI(title="Glassbox Credit", version="1", lifespan=lifespan)
    app.include_router(applications)
    problems.install(app)

    def openapi() -> dict[str, Any]:
        if app.openapi_schema is None:
            schema = get_openapi(title=app.title, version=app.version, routes=app.routes)
            app.openapi_schema = _with_problem_media_type(schema)
        return app.openapi_schema

    app.openapi = openapi  # type: ignore[method-assign]
    return app


def _with_problem_media_type(schema: dict[str, Any]) -> dict[str, Any]:
    """FastAPI describes every answer as `application/json`. Errors have a type of their own."""
    for path in schema["paths"].values():
        for operation in path.values():
            for status, answer in operation["responses"].items():
                if status >= "400":
                    answer["content"] = {problems.MEDIA_TYPE: answer["content"]["application/json"]}
    return schema
