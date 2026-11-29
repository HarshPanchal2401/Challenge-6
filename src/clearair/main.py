"""FastAPI application factory. Run with `uv run clearair-dev`."""

import os
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI
from fastapi.middleware.gzip import GZipMiddleware
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.requests import Request
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

from clearair import __version__
from clearair.ai.service import provider_for
from clearair.ai.throttle import Throttle
from clearair.cache import build_cache
from clearair.config import get_settings
from clearair.routes import api, fragments, pages
from clearair.ui.templating import STATIC_DIR, templates

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "X-Frame-Options": "DENY",
    # Geolocation is used (opt-in) for "use my location"; everything else is off.
    "Permissions-Policy": "geolocation=(self), camera=(), microphone=(), payment=()",
}


class CachedStaticFiles(StaticFiles):
    """Static files with long-lived caching when the URL carries a `?v=` version."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        if response.status_code == 200 and b"v=" in scope.get("query_string", b""):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


HTTP_TIMEOUT = httpx.Timeout(8.0, connect=4.0)
USER_AGENT = f"ClearAir/{__version__} (air-quality assistant)"


def create_app(transport: httpx.AsyncBaseTransport | None = None) -> FastAPI:
    """Build the app. `transport` lets tests replace all outbound HTTP (httpx.MockTransport)."""
    settings = get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with httpx.AsyncClient(
            transport=transport or httpx.AsyncHTTPTransport(retries=1),
            timeout=HTTP_TIMEOUT,
            headers={"User-Agent": USER_AGENT},
        ) as client:
            app.state.http = client
            app.state.cache = build_cache(
                client,
                settings.upstash_redis_rest_url,
                settings.upstash_redis_rest_token.get_secret_value()
                if settings.upstash_redis_rest_token
                else None,
                # The deployed function bundle is read-only, so keep the cache in memory.
                persist_path=(
                    Path(".cache/clearair.db")
                    if transport is None and os.getenv("VERCEL") != "1"
                    else None
                ),
            )
            app.state.provider = provider_for(settings)
            app.state.throttle = Throttle()
            yield

    app = FastAPI(
        title="ClearAir",
        version=__version__,
        docs_url="/api/docs" if settings.debug else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if settings.debug else None,
        lifespan=lifespan,
    )

    app.add_middleware(GZipMiddleware, minimum_size=500)

    @app.middleware("http")
    async def security_headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        return response

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException) -> Response:
        if request.url.path.startswith("/api/"):
            from fastapi.exception_handlers import http_exception_handler

            return await http_exception_handler(request, exc)
        return templates.TemplateResponse(
            request,
            "pages/error.html",
            {"status_code": exc.status_code},
            status_code=exc.status_code,
        )

    app.mount("/static", CachedStaticFiles(directory=STATIC_DIR), name="static")
    app.include_router(api.router)
    app.include_router(fragments.router)
    app.include_router(pages.router)
    return app


app = create_app()
