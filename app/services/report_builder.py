# app/services/report_builder.py
from typing import Dict, Any, List
from sqlmodel import Session, select
from datetime import datetime
from ..models import Server
from .veeam_client import VeeamClient

async def _probe_server(s: Server) -> Dict[str, Any]:
    # ⚠️ SIN desencriptar: no pasamos password para respetar tu política
    # El cliente usará token/credenciales del entorno (settings/env) si aplican.
    vc = VeeamClient(
        base_url=s.base_url,
        verify_tls=s.verify_tls,
        username=None,
        password=None,
        access_token=None,
    )
    row: Dict[str, Any] = {"server_id": s.id, "name": s.name, "base_url": s.base_url}
    try:
        st = await vc.server_time()
        mounts = await vc.get_all_content_publication_mounts()
        row.update({
            "status": "ok",
            "serverTime": st,
            "contentPublicationMountsCount": len(mounts),
            "contentPublicationMounts": mounts[:20],
        })
    except Exception as e:
        row.update({"status": "error", "error": f"{type(e).__name__}"})
    return row

async def build_consolidated_report(session: Session) -> Dict[str, Any]:
    servers: List[Server] = session.exec(select(Server).where(Server.enabled == True)).all()
    rows = [await _probe_server(s) for s in servers]

    totals = {
        "servers": len(rows),
        "ok": sum(1 for r in rows if r.get("status") == "ok"),
        "errors": sum(1 for r in rows if r.get("status") != "ok"),
        "mounts": sum(int(r.get("contentPublicationMountsCount", 0) or 0) for r in rows),
    }

    return {
        "generatedBy": "backend-consolidated",
        "generatedAt": datetime.utcnow().isoformat() + "Z",
        "totals": totals,
        "servers": rows,
    }

def render_consolidated_html(report: Dict[str, Any]) -> str:
    t = report["totals"]
    head = (
        f'<h2 style="margin:0 0 8px">Veeam – Reporte Consolidado</h2>'
        f'<p style="margin:0 0 12px;color:#555">Generado: {report.get("generatedAt","")}</p>'
        f'<p style="margin:0 0 16px"><b>Servidores:</b> {t["servers"]} | '
        f'<b>OK:</b> {t["ok"]} | '
        f'<b>Errores:</b> {t["errors"]} | '
        f'<b>Total Mounts:</b> {t["mounts"]}</p>'
    )

    def _row_html(s: Dict[str, Any]) -> str:
        status = "✅" if s.get("status") == "ok" else "❌"
        mounts = s.get("contentPublicationMountsCount", 0)
        return (
            "<tr>"
            f"<td>{s.get('name','')}</td>"
            f"<td>{s.get('base_url','')}</td>"
            f'<td style="text-align:center">{status}</td>'
            f'<td style="text-align:right">{mounts}</td>'
            "</tr>"
        )

    body_rows = "".join(_row_html(s) for s in report.get("servers", []))
    if not body_rows:
        body_rows = '<tr><td colspan="4" style="text-align:center;color:#888">Sin servidores</td></tr>'

    table = (
        '<table border="1" cellpadding="6" cellspacing="0" style="border-collapse:collapse;font-family:Segoe UI,Arial">'
        '<thead><tr style="background:#f3f4f6">'
        "<th>Servidor</th><th>URL</th><th>Estado</th><th>Mounts</th>"
        "</tr></thead>"
        f"<tbody>{body_rows}</tbody>"
        "</table>"
    )

    return f"<html><body>{head}{table}</body></html>"
