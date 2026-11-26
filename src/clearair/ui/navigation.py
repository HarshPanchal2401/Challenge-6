"""The app's page registry: one source of truth for routes, nav links and page titles."""

from dataclasses import dataclass

from clearair.config import Settings


@dataclass(frozen=True, slots=True)
class Page:
    key: str  # also the i18n namespace: nav.<key>, pages.<key>.*
    path: str
    icon: str
    in_nav: bool = True
    feature_flag: str | None = None  # Settings attribute that must be truthy


PAGES: tuple[Page, ...] = (
    Page("dashboard", "/dashboard", "wind"),
    Page("plan", "/plan", "clock"),
    Page("indoor", "/indoor", "house", in_nav=False),
    Page("alternatives", "/alternatives", "leaf", in_nav=False),
    Page("chat", "/chat", "message-circle"),
    Page("impact", "/impact", "chart-line"),
    Page("community", "/community", "users", feature_flag="feature_community"),
    Page("settings", "/settings", "sliders"),
    Page("onboarding", "/onboarding", "map-pin", in_nav=False),
)


def is_enabled(page: Page, settings: Settings) -> bool:
    return page.feature_flag is None or bool(getattr(settings, page.feature_flag))


def nav_pages(settings: Settings) -> list[Page]:
    return [p for p in PAGES if p.in_nav and is_enabled(p, settings)]
