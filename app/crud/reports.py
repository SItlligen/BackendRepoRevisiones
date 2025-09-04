from sqlmodel import Session
from ..models import Report

def save_report(session: Session, source: str, payload_json: str, email_sent: bool) -> Report:
    rpt = Report(source=source, payload_json=payload_json, email_sent=email_sent)
    session.add(rpt)
    session.commit()
    session.refresh(rpt)
    return rpt
