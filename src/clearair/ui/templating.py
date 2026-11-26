"""Jinja2 setup: per-request locale, translator, navigation and cache-busted static URLs."""

from pathlib import Path
from typing import Any

from fastapi.templating import Jinja2Templates
from starlette.requests import Request

from clearair import __version__
from clearair.config import get_settings
from clearair.i18n import LOCALES, is_available, resolve_locale, translator
from clearair.ui.icons import icon
from clearair.ui.navigation import nav_pages

PACKAGE_DIR = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = PACKAGE_DIR / "templates"
STATIC_DIR = PACKAGE_DIR / "static"


def static_url(path: str) -> str:
    """URL for a static file with a version query for long-lived browser caching.

    Uses the file's mtime so edits in development bust the cache immediately.
    """
    file = STATIC_DIR / path
    try:
        version = format(int(file.stat().st_mtime), "x")
    except OSError:
        version = __version__
    return f"/static/{path}?v={version}"


def _request_context(request: Request) -> dict[str, Any]:
    settings = get_settings()
    locale = resolve_locale(request)
    return {
        "locale": locale,
        "t": translator(locale.code),
        "available_locales": [loc for code, loc in LOCALES.items() if is_available(code)],
        "nav": nav_pages(settings),
        "current_path": request.url.path,
        "settings": settings,
    }


templates = Jinja2Templates(directory=TEMPLATES_DIR, context_processors=[_request_context])
templates.env.globals.update(icon=icon, static_url=static_url, app_version=__version__)
