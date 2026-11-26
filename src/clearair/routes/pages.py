"""Server-rendered pages."""

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

from clearair.config import get_settings
from clearair.ui.navigation import PAGES, Page, is_enabled
from clearair.ui.templating import templates

router = APIRouter(default_response_class=HTMLResponse)


@router.get("/", name="landing")
async def landing(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(request, "pages/landing.html")


def _register_placeholder(page: Page) -> None:
    """Each app section starts as a placeholder and is replaced as its phase lands."""

    async def view(request: Request) -> HTMLResponse:
        if not is_enabled(page, get_settings()):
            raise HTTPException(status_code=404)
        return templates.TemplateResponse(request, "pages/placeholder.html", {"page": page})

    router.add_api_route(page.path, view, methods=["GET"], name=page.key)


for _page in PAGES:
    _register_placeholder(_page)
