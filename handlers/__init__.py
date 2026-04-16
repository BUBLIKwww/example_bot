from aiogram import Router

from . import admin, booking, profile, start


def setup_routers() -> Router:
    root = Router()
    root.include_router(admin.router)
    root.include_router(profile.router)
    root.include_router(start.router)
    root.include_router(booking.router)
    return root
