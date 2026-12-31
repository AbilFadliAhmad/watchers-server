from fastapi import APIRouter

from .clients import router as clients_router
from .installers import root_router as upload_router, router as installers_router
from .pages import router as pages_router
from .roles import router as roles_router
from .rooms import router as rooms_router
from .users import router as users_router

api_router = APIRouter(prefix="/api")
api_router.include_router(users_router, tags=["Users"])
api_router.include_router(roles_router, tags=["Roles"])
api_router.include_router(rooms_router, tags=["Rooms"])
api_router.include_router(clients_router, tags=["Clients & Stream"])
api_router.include_router(installers_router, tags=["Installers"])

__all__ = ["api_router", "pages_router", "upload_router"]