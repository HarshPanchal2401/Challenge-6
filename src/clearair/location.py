"""The user's chosen location: stored in a first-party cookie, rounded to ~11 km.

The server needs the location to fetch the forecast, so it lives in a cookie rather than
browser-only storage. Coordinates are rounded to 0.1° before storage. On Vercel we can
also suggest a city from the platform's IP-geolocation headers (never stored unless the
user confirms it).
"""

import base64
import binascii
import re
from typing import Literal
from urllib.parse import unquote, urlsplit

from pydantic import BaseModel, Field, ValidationError, field_validator
from starlette.requests import Request
from starlette.responses import Response

from clearair.air.service import round_coord

COOKIE_NAME = "clearair_loc"
COOKIE_MAX_AGE = 365 * 24 * 60 * 60
_SAFE_NEXT = re.compile(r"^/[A-Za-z0-9/_-]*$")


class SavedLocation(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    name: str = Field(default="", max_length=80)
    region: str | None = Field(default=None, max_length=80)
    country: str | None = Field(default=None, max_length=80)
    cc: str | None = Field(default=None, pattern=r"^[A-Za-z]{2}$")  # ISO country code
    source: Literal["search", "device", "ip"] = "search"

    @field_validator("lat", "lon")
    @classmethod
    def _round(cls, v: float) -> float:
        return round_coord(v)

    @field_validator("name", "region", "country")
    @classmethod
    def _clean(cls, v: str | None) -> str | None:
        return " ".join(v.split()) if v else v

    @property
    def label(self) -> str:
        parts = [
            p
            for p in (self.name, self.region if self.region != self.name else None, self.country)
            if p
        ]
        return ", ".join(parts)


def encode(location: SavedLocation) -> str:
    return base64.urlsafe_b64encode(location.model_dump_json().encode()).decode().rstrip("=")


def decode(value: str) -> SavedLocation | None:
    try:
        raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
        return SavedLocation.model_validate_json(raw)
    except (binascii.Error, ValueError, ValidationError):
        return None


def from_cookie(request: Request) -> SavedLocation | None:
    value = request.cookies.get(COOKIE_NAME)
    return decode(value) if value else None


def from_platform_headers(request: Request) -> SavedLocation | None:
    """City suggested by Vercel's IP geolocation headers, if deployed there."""
    headers = request.headers
    lat, lon = headers.get("x-vercel-ip-latitude"), headers.get("x-vercel-ip-longitude")
    if not lat or not lon:
        return None
    try:
        return SavedLocation(
            lat=float(lat),
            lon=float(lon),
            name=unquote(headers.get("x-vercel-ip-city", ""))[:80],
            country=headers.get("x-vercel-ip-country") or None,
            source="ip",
        )
    except (ValueError, ValidationError):
        return None


def save(response: Response, request: Request, location: SavedLocation) -> None:
    secure = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    response.set_cookie(
        COOKIE_NAME,
        encode(location),
        max_age=COOKIE_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=secure,
    )


def clear(response: Response) -> None:
    response.delete_cookie(COOKIE_NAME, samesite="lax")


def safe_next(target: str | None, default: str = "/dashboard") -> str:
    """Only allow same-site relative paths as redirect targets (no open redirects)."""
    return target if target and _SAFE_NEXT.fullmatch(target) else default


def is_same_origin(request: Request) -> bool:
    """Reject cross-site form posts. Browsers send Origin (or Referer) on POST."""
    source = request.headers.get("origin") or request.headers.get("referer")
    if not source:
        return True  # privacy settings may strip both; SameSite=Lax still protects the cookie
    host = request.headers.get("host", "")
    return urlsplit(source).netloc == host
