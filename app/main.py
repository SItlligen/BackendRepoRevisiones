# app/main.py
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
import os

from .config import settings
from .database import init_db

# Routers existentes
from .routers import auth, servers, veeam, reports, jobs, diag, jobs_activity
from .routers import users as users_router
from .routers import veeam_jobs
# NUEVOS routers “fast” e “inventory”
from .routers import veeam_fast, veeam_inventory
# 👇 Incluye backups
from .routers import veeam_backups

def create_app() -> FastAPI:
    app = FastAPI(title="Veeam CRUD Backend", version="0.1.0")

    init_db()

    extra_origin = os.getenv("FRONTEND_ORIGIN", "").strip()
    allow_origins = ["http://localhost:5173", "http://127.0.0.1:5173"], ["*"]
    if extra_origin:
        allow_origins.append(extra_origin)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Routers
    app.include_router(auth.router)
    app.include_router(servers.router)
    app.include_router(veeam.router)
    app.include_router(reports.router)
    app.include_router(jobs_activity.router)
    app.include_router(jobs.router)
    app.include_router(diag.router)
    app.include_router(users_router.router)
    app.include_router(veeam_jobs.router)
    app.include_router(veeam_fast.router)
    app.include_router(veeam_inventory.router)
    app.include_router(veeam_backups.router) 

    @app.get("/health", tags=["system"])
    def health():
        return {"status": "ok"}

    if getattr(settings, "enable_scheduler", False):
        try:
            from .jobs import start_scheduler, stop_scheduler
        except Exception as e:
            print(f"[WARN] scheduler import: {e}")
            def start_scheduler(): ...
            def stop_scheduler():  ...

        @app.on_event("startup")
        async def _startup():
            try:
                start_scheduler()
            except Exception as e:
                print(f"[WARN] scheduler start: {e}")

        @app.on_event("shutdown")
        async def _shutdown():
            try:
                stop_scheduler()
            except Exception as e:
                print(f"[WARN] scheduler shutdown: {e}")

    return app


app = create_app()
