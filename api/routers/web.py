"""
Web Router – /web/* HTML şablon uç noktaları
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from api.dependencies import get_optional_current_user
from api.schemas import CurrentUser
from web_app import templates

router = APIRouter(prefix="/web", tags=["web"])


def _get_pb_base(request: Request) -> str:
    """PB base URL'ini request'ten veya config'ten alır."""
    from config import pb_browser_url

    return pb_browser_url()


@router.get("/", response_class=HTMLResponse)
async def dashboard(
    request: Request,
    current_user: CurrentUser | None = Depends(get_optional_current_user),
):
    """Ana dashboard sayfası."""
    return templates.TemplateResponse(
        request,
        "dashboard.html",
        {
            "request": request,
            "pb_base": _get_pb_base(request),
        },
    )


@router.get("/login", response_class=HTMLResponse)
async def login_page(
    request: Request,
    current_user: CurrentUser | None = Depends(get_optional_current_user),
):
    """Giriş sayfası."""
    if current_user is not None:
        return RedirectResponse(url="/web/", status_code=302)

    return templates.TemplateResponse(
        request,
        "login.html",
        {
            "request": request,
            "pb_base": _get_pb_base(request),
        },
    )


@router.get("/decisions/new", response_class=HTMLResponse)
async def decision_form_page(
    request: Request,
    current_user: CurrentUser | None = Depends(get_optional_current_user),
):
    """Yeni karar girişi sayfası."""
    return templates.TemplateResponse(
        request,
        "decision_form.html",
        {
            "request": request,
            "pb_base": _get_pb_base(request),
        },
    )
