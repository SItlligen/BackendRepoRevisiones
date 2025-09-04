import smtplib
from email.message import EmailMessage
from ..config import settings

def send_mail(subject: str, body: str):
    """Envío en texto plano (back-compat)."""
    _send(subject, body, None)

def send_mail_html(subject: str, html: str, text_fallback: str = "Veeam reporte"):
    """Envío HTML con fallback de texto."""
    _send(subject, text_fallback, html)

#Internos
def _build_message(subject: str, text: str, html: str | None) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = settings.mail_from or "report@localhost"
    msg["To"] = settings.mail_to or "ops@localhost"
    msg["Subject"] = subject
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype="html")
    return msg

def _smtp():
    s = smtplib.SMTP(settings.smtp_host or "localhost", settings.smtp_port or 25)
    if settings.smtp_user:
        s.starttls()
        s.login(settings.smtp_user, settings.smtp_pass)
    return s

def _send(subject: str, text: str, html: str | None):
    with _smtp() as s:
        s.send_message(_build_message(subject, text, html))
