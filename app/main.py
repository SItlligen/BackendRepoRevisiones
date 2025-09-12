# app/main.py
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import settings
from .database import init_db
from .routers import auth, servers, veeam, reports, jobs, diag, jobs_activity
from .routers import users as users_router
from .routers import veeam_jobs, veeam_fast, veeam_inventory, veeam_backups
from .routers import encryption as encryption_router

def create_app() -> FastAPI:
    app = FastAPI(title="Veeam CRUD Backend", version="0.1.0")

    init_db()

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Routers de siempre
    app.include_router(auth.router)
    app.include_router(servers.router)
    app.include_router(veeam.router)
    app.include_router(reports.router)
    app.include_router(jobs_activity.router)
    app.include_router(jobs.router)
    app.include_router(diag.router)
    app.include_router(users_router.router)

    # Rutas Veeam usadas por el frontend
    app.include_router(veeam_jobs.router)       # /veeam/jobs/...
    app.include_router(veeam_fast.router)       # /veeam/fast/...
    app.include_router(veeam_inventory.router)  # /veeam/inventory/...
    app.include_router(veeam_backups.router)    # /veeam/backups/...

    app.include_router(encryption_router.router)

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
