from __future__ import annotations

import json
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlmodel import Session, select

from .database import engine
from .crud.reports import save_report
from .config import settings
from .services.report_builder import build_consolidated_report, render_consolidated_html
from .services.mailer import send_mail_html
from .models import Server

# Scheduler global + guardas para evitar duplicados (ej. --reload)
_scheduler: AsyncIOScheduler | None = None
_started = False


async def run_report_job():
    """
    Si hay servidores habilitados en DB, construye el consolidado y (si hay SMTP)
    envía 1 correo; siempre persiste el resultado en la tabla de reportes.
    """
    with Session(engine) as session:
        # chequear existencia sin traer toda la tabla
        has_servers = session.exec(
            select(Server.id).where(Server.enabled == True).limit(1)
        ).first() is not None
        if not has_servers:
            print("[scheduler] Sin servidores en DB, omitiendo ejecución.")
            return

        # OJO: si build_consolidated_report es síncrona en tu proyecto, quita 'await'
        payload = await build_consolidated_report(session)
        html = render_consolidated_html(payload)

        email_sent = False
        try:
            if settings.smtp_host and settings.mail_to:
                send_mail_html("[Veeam] Reporte consolidado", html)
                email_sent = True
        except Exception as e:
            print(f"[scheduler mail] {type(e).__name__}: {e}")

        save_report(
            session,
            source="consolidated-db",
            payload_json=json.dumps(payload),
            email_sent=email_sent,
        )
        print(f"[scheduler] Reporte guardado. email_sent={email_sent}")


def start_scheduler():
    """
    Inicia el scheduler una sola vez. Soporta:
      - settings.schedule_tz (opcional, ej. 'America/Guayaquil')
      - settings.schedule_cron (opcional, estilo crontab, ej. '*/30 * * * *')
      - o por defecto: settings.schedule_hour + settings.schedule_minute
    """
    global _scheduler, _started
    if _started or not settings.enable_scheduler:
        return

    tz = getattr(settings, "schedule_tz", None) or None
    cron_expr = getattr(settings, "schedule_cron", None)

    if cron_expr:
        trigger = CronTrigger.from_crontab(cron_expr, timezone=tz)
    else:
        trigger = CronTrigger(
            hour=settings.schedule_hour,
            minute=settings.schedule_minute,
            timezone=tz,
        )

    _scheduler = AsyncIOScheduler()
    _scheduler.add_job(
        run_report_job,
        trigger=trigger,
        id="daily_report",
        replace_existing=True,
        misfire_grace_time=600,
        coalesce=True,
        max_instances=1,
        jitter=60,
    )
    _scheduler.start()
    when = cron_expr or f"{settings.schedule_hour:02d}:{settings.schedule_minute:02d}"
    print(f"[scheduler] Programado en {when} (tz={tz or 'local'})")
    _started = True


def stop_scheduler():
    """Apaga el scheduler limpiamente (útil en shutdown y tests)."""
    global _scheduler, _started
    try:
        if _scheduler:
            _scheduler.shutdown(wait=False)
    finally:
        _scheduler = None
        _started = False
