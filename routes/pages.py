import asyncio
import os
from functools import wraps
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from auth_middleware import get_current_user
from client_helper import get_all_diagnostics
from config import TIME_RANGE_MAP
from services.dashboard_service import fetch_domain_devices, get_management_data
from services.log_service import get_logs_data

router = APIRouter()
templates = Jinja2Templates(directory="templates")


def static_v(path: str) -> str:
    file_path = os.path.join("static", path)
    if os.path.exists(file_path):
        mtime = int(os.path.getmtime(file_path))
        return f"/static/{path}?v={mtime}"
    return f"/static/{path}"


templates.env.globals["static_v"] = static_v


def _copy_set_cookies(src_response: Response, target_response):
    """Menyalin header set-cookie (misal saat refresh token) ke Response/TemplateResponse."""
    if src_response is not None and hasattr(target_response, "headers"):
        for key, value in src_response.headers.items():
            if key.lower() == "set-cookie":
                target_response.headers.append("set-cookie", value)
    return target_response


def guest_only(redirect_to: str = "/control"):
    """Untuk halaman publik/tamu: jika sudah login -> redirect ke /control."""
    def decorator(func):
        @wraps(func)
        async def wrapper(*args, **kwargs):
            request: Request = kwargs.get("request")
            response: Response = kwargs.get("response") or Response()

            try:
                user = await get_current_user(request, response)
                if user:
                    res = RedirectResponse(url=redirect_to, status_code=status.HTTP_302_FOUND)
                    return _copy_set_cookies(response, res)
            except HTTPException:
                pass

            result = await func(*args, **kwargs)
            return _copy_set_cookies(response, result)

        return wrapper
    return decorator


def login_required(login_url: str = "/login"):
    """Untuk halaman terproteksi: jika belum login -> redirect ke login_url."""
    def decorator(func):
        @wraps(func)
        async def wrapper(*args, **kwargs):
            request: Request = kwargs.get("request")
            response: Response = kwargs.get("response") or Response()

            try:
                user = await get_current_user(request, response)
                if not user:
                    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
                request.state.user = user
            except HTTPException as e:
                if e.status_code == status.HTTP_401_UNAUTHORIZED:
                    return RedirectResponse(url=login_url, status_code=status.HTTP_302_FOUND)
                raise

            result = await func(*args, **kwargs)
            return _copy_set_cookies(response, result)

        return wrapper
    return decorator


def _get_current_domain(request: Request) -> str:
    forwarded_host = request.headers.get("x-forwarded-host", "").strip()
    if forwarded_host:
        return forwarded_host.split(",")[0].strip().split(":")[0].lower()

    host = request.headers.get("host", "").strip()
    if host:
        return host.split(":")[0].lower()

    return (request.base_url.hostname or "").lower()


# --- HALAMAN PUBLIK ---
@router.get("/")
@guest_only("/control")
async def get_home(request: Request, response: Response):
    return templates.TemplateResponse(request=request, name="index.html")


@router.get("/landing")
@guest_only("/control")
async def get_landing(request: Request, response: Response):
    return templates.TemplateResponse(request=request, name="landing.html")


@router.get("/login", response_class=HTMLResponse)
@guest_only("/control")
async def get_login_page(request: Request, response: Response):
    return templates.TemplateResponse(request=request, name="login.html")


# --- HALAMAN TERPROTEKSI ---
@router.get("/license")
@login_required("/login")
async def get_license(request: Request, response: Response):
    domain = _get_current_domain(request)
    domain_data = await fetch_domain_devices(domain)

    return templates.TemplateResponse(
        request=request,
        name="license.html",
        context={
            "current_domain": domain,
            "is_bound": domain_data["bound"],
            "credential_key": domain_data["credential_key"],
            "tier": domain_data["tier"],
            "max_devices": domain_data["max_devices"],
            "devices": domain_data["devices"],
            "expired_at": domain_data["expired_at"],
        },
    )


@router.get("/control")
@login_required("/")
async def get_control(request: Request, response: Response):
    from main import STREAM_CONFIG

    user = request.state.user
    role = user.get("role")
    room = user.get("room")
    mgmt_data = await get_management_data(role, room)
    print('makanan', mgmt_data['clients'])

    return templates.TemplateResponse(
        request=request,
        name="control.html",
        context={
            "user": user,
            "users": mgmt_data["users"],
            "rooms": mgmt_data["rooms"],
            "groups": mgmt_data["groups"],
            "clients": mgmt_data["clients"],
            "roles": mgmt_data["roles"],
            "installers": mgmt_data["installers"],
            "stream_config": STREAM_CONFIG,
        },
    )


@router.get("/logs", response_class=HTMLResponse)
@login_required("/login")
async def get_logs_page(
    request: Request,
    response: Response,
    action: Optional[str] = Query(None),
    time_range: Optional[str] = Query("1w"),
):
    user = request.state.user
    selected_time = time_range if time_range in TIME_RANGE_MAP else "1w"

    data = await get_logs_data(
        current_user=user,
        action=action,
        time_range=selected_time,
    )

    return templates.TemplateResponse(
        request=request,
        name="logs.html",
        context={
            "user": user,
            "violations_summary": data["violations_summary"],
            "logs": data["logs"],
            "selected_action": action or "",
            "selected_time_range": selected_time,
        },
    )


@router.get("/health", response_class=HTMLResponse)
@login_required("/login")
async def devices_page(request: Request):
    user = request.state.user
    devices = await asyncio.to_thread(get_all_diagnostics)

    return templates.TemplateResponse(
        request=request,
        name="health.html",
        context={
            "request": request,
            "user": user,
            "devices": devices,
        },
    )