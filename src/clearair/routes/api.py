"""JSON API. Phase 2+ adds air-quality, geocode, plan, hacks, alternatives and chat routes."""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from clearair import __version__
from clearair.config import get_settings

router = APIRouter(prefix="/api", tags=["api"])


class Health(BaseModel):
    status: Literal["ok"] = "ok"
    version: str
    ai_mode: Literal["groq", "mock"]


@router.get("/health")
async def health() -> Health:
    """Liveness check. Reports whether AI runs against Groq or the mock provider."""
    return Health(version=__version__, ai_mode="groq" if get_settings().ai_enabled else "mock")
