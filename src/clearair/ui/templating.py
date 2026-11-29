"""Jinja2 setup: per-request locale, translator, navigation and cache-busted static URLs."""

import re
from pathlib import Path
from typing import Any

from fastapi.templating import Jinja2Templates
from starlette.requests import Request

from clearair import __version__
from clearair import location as loc
from clearair.air.aqi_convert import CATEGORIES, Scale
from clearair.config import get_settings
from clearair.health.emergency import emergency_guide
from clearair.i18n import LOCALES, is_available, resolve_locale, translator
from clearair.i18n.formatting import Formatter
from clearair.ui.icons import icon
from clearair.ui.navigation import nav_pages
from clearair.ui.viz import aqi_gauge, meter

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


# AQI level (0-5) -> visual treatment. Colour is never the only signal: every use pairs it
# with the icon and the category label. Full class names so Tailwind's scanner sees them.
AQI_LEVEL_BG = (
    "bg-aqi-good",
    "bg-aqi-moderate",
    "bg-aqi-usg",
    "bg-aqi-unhealthy",
    "bg-aqi-very-unhealthy",
    "bg-aqi-hazardous",
)
AQI_LEVEL_ICON = ("smile", "meh", "circle-alert", "frown", "triangle-alert", "octagon-alert")
AQI_LEVEL_AIR = ("good", "moderate", "usg", "unhealthy", "very-unhealthy", "hazardous")


# Which chat starter questions the "Ask ClearAir" dock shows on each page (chat.page_starters.*).
SECTION_OF = {
    "/dashboard": "dashboard",
    "/plan": "plan",
    "/indoor": "indoor",
    "/alternatives": "alternatives",
    "/impact": "impact",
    "/community": "community",
    "/family": "family",
    "/settings": "settings",
    "/onboarding": "family",
}


def us_category_names(t: Any) -> list[str]:
    return [str(t("aqi.us." + c)) for c in CATEGORIES[Scale.US]]


_CODE = re.compile(r"^[a-z]+(?:_[a-z]+)*$")


def plain(text: str, t: Any) -> str:
    """Show a code the AI may echo (e.g. "car_petrol", "lpg") as its plain label."""
    if not _CODE.match(text):
        return text
    for group in ("commute", "heating", "cooking"):
        key = f"options.{group}.{text}"
        if (label := t(key)) != key:
            return str(label)
    return text.replace("_", " ").capitalize()


def _request_context(request: Request) -> dict[str, Any]:
    settings = get_settings()
    locale = resolve_locale(request)
    t = translator(locale.code)
    saved = loc.from_cookie(request)
    return {
        "locale": locale,
        "t": t,
        "fmt": Formatter(locale.lang, t),
        "available_locales": [loc for code, loc in LOCALES.items() if is_available(code)],
        "nav": nav_pages(settings),
        "current_path": request.url.path,
        "saved_place": saved,
        "emergency_guide": emergency_guide(saved.cc if saved else None, saved.country or saved.name if saved else None),
        "settings": settings,
    }


templates = Jinja2Templates(directory=TEMPLATES_DIR, context_processors=[_request_context])
templates.env.filters["plain"] = plain
templates.env.globals.update(
    icon=icon,
    static_url=static_url,
    app_version=__version__,
    aqi_bg=AQI_LEVEL_BG,
    aqi_icon=AQI_LEVEL_ICON,
    aqi_air=AQI_LEVEL_AIR,
    us_categories=CATEGORIES[Scale.US],
    section_of=SECTION_OF,
    aqi_gauge=aqi_gauge,
    meter=meter,
    us_category_names=us_category_names,
)
