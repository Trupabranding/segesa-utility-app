"""Transactional account email. Never return or log bearer links."""
import logging
import smtplib
import ssl
from email.message import EmailMessage
from urllib.parse import urlsplit

from pydantic import TypeAdapter, EmailStr, ValidationError
from app.config import settings

logger = logging.getLogger(__name__)


def email_available():
    if not all((settings.auth_smtp_host, settings.auth_smtp_username,
                settings.auth_smtp_password.get_secret_value(), settings.auth_email_from,
                settings.auth_web_origin)):
        return False
    try:
        origin = urlsplit(settings.auth_web_origin)
        if (origin.scheme != "https" or not origin.hostname or origin.username
                or origin.password or origin.path or origin.query or origin.fragment
                or settings.auth_web_origin not in settings.cors_origins):
            return False
        TypeAdapter(EmailStr).validate_python(settings.auth_email_from)
    except (ValueError, ValidationError):
        return False
    return True


def deliver(email: str, purpose: str, token: str):
    if not email_available():
        return
    path = "/reset-password" if purpose == "recovery" else "/accept-invitation"
    link = settings.auth_web_origin + path + "#token=" + token
    msg = EmailMessage()
    msg["From"] = settings.auth_email_from
    msg["To"] = email
    msg["Subject"] = "SEGESA: acceso a su cuenta"
    msg.set_content("Abra este enlace de un solo uso para continuar:\n" + link
                    + "\nSi no esperaba este mensaje, contacte con SEGESA.")
    try:
        with smtplib.SMTP_SSL(settings.auth_smtp_host, settings.auth_smtp_port,
                              timeout=10, context=ssl.create_default_context()) as smtp:
            smtp.login(settings.auth_smtp_username, settings.auth_smtp_password.get_secret_value())
            smtp.send_message(msg)
    except (OSError, smtplib.SMTPException):
        # SMTP replies can include addresses and message content; never log them.
        logger.warning("Account email delivery failed")
