"""
Web Router – /web/* HTML şablon uç noktaları
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from api.dependencies import get_optional_current_user
from api.schemas import CurrentUser

router = APIRouter(prefix="/web", tags=["web"])

# Jinja2 templates
templates = Jinja2Templates(directory="web_app/templates")


def _get_pb_base(request: Request) -> str:
    """PB base URL'ini request'ten veya config'ten alır."""
    return getattr(request.app.state, "pb_base", "http://pocketbase:8090")


@router.get("/", response_class=HTMLResponse)
async def dashboard(
    request: Request,
    current_user: CurrentUser | None = Depends(get_optional_current_user),
):
    """Ana dashboard sayfası."""
    if current_user is None:
        return RedirectResponse(url="/web/login", status_code=302)

    return templates.TemplateResponse(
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
    if current_user is None:
        return RedirectResponse(url="/web/login", status_code=302)

    return templates.TemplateResponse(
        "decision_form.html",
        {
            "request": request,
            "pb_base": _get_pb_base(request),
        },
    )
