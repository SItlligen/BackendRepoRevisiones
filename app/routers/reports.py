# app/routers/reports.py
import json
from fastapi import APIRouter, Depends, Query
from sqlmodel import Session, select
from ..database import get_session
from ..crud.reports import save_report
from ..services.veeam_client import VeeamClient
from ..services.mailer import send_mail, send_mail_html
from ..services.report_builder import build_consolidated_report, render_consolidated_html
from ..models import Server

router = APIRouter(prefix="/reports", tags=["reports"])

def _should_use_db(scope: str, session: Session) -> bool:
    """
    scope:
      - auto: si hay servers en DB => consolidado multi-servidor; si no => .env
      - db:   fuerza consolidado usando los servers en DB
      - env:  usa solo el server del .env
    """
    if scope == "db":
        return True
    if scope == "env":
        return False
    return session.exec(select(Server.id).where(Server.enabled == True)).first() is not None

@router.post("/generate")
async def generate_report(
    send_email: bool = False,
    scope: str = Query("auto", pattern="^(auto|db|env)$"),
    session: Session = Depends(get_session),
):
    """
    scope:
      - auto: si hay servers en DB => consolidado multi-servidor; si no => usa .env
      - db:   fuerza consolidado usando los servers en DB
      - env:  usa solo el server del .env (intenta endpoint oficial y sino consolidado simple)
    """
    if _should_use_db(scope, session):
        payload = await build_consolidated_report(session)
        source = "consolidated-db"

        if send_email:
            try:
                html = render_consolidated_html(payload)
                send_mail_html("[Veeam] Reporte consolidado", html)
            except Exception as e:
                print(f"[mailer-html] {type(e).__name__}: {e}")

        rpt = save_report(
            session,
            source=source,
            payload_json=json.dumps(payload),
            email_sent=send_email,
        )
        return {"id": rpt.id, "source": rpt.source, "email_sent": rpt.email_sent, "result": payload}

    # Modo .env (un solo server)
    vc = VeeamClient()
    result = await vc.try_create_license_report()
    payload = result["result"]
    source = result["type"]

    email_sent = False
    if send_email:
        try:
            send_mail(
                subject="[Veeam] Reporte oficial" if source == "veeam" else "[Veeam] Reporte consolidado",
                body=json.dumps(payload, indent=2)[:90000],
            )
            email_sent = True
        except Exception as e:
            print(f"[mailer] {type(e).__name__}: {e}")

    rpt = save_report(session, source=source, payload_json=json.dumps(payload), email_sent=email_sent)
    return {"id": rpt.id, "source": rpt.source, "email_sent": rpt.email_sent, "result": payload}
