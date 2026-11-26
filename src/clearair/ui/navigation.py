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
    group: str = "main"  # left menu section: "main" (sections) or "you" (family & settings)


PAGES: tuple[Page, ...] = (
    Page("dashboard", "/dashboard", "sun"),
    Page("indoor", "/indoor", "house"),
    Page("alternatives", "/alternatives", "leaf"),
    Page("impact", "/impact", "chart-line"),
    Page("community", "/community", "users"),
    Page("family", "/family", "heart", group="you"),
    Page("settings", "/settings", "sliders", group="you"),
    Page("plan", "/plan", "clock", in_nav=False),
    Page("chat", "/chat", "message-circle", in_nav=False),
    Page("onboarding", "/onboarding", "map-pin", in_nav=False),
)


def is_enabled(page: Page, settings: Settings) -> bool:
    return page.feature_flag is None or bool(getattr(settings, page.feature_flag))


def nav_pages(settings: Settings) -> list[Page]:
    return [p for p in PAGES if p.in_nav and is_enabled(p, settings)]
