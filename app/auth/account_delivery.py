"""Transactional account email. Never return or log bearer links."""
import logging
import smtplib
import ssl
from email.message import EmailMessage
from urllib.parse import urlsplit

from pydantic import TypeAdapter, EmailStr, ValidationError
from app.config import settings

logger = logging.getLogger(__name__)


def valid_web_origin(config):
    try:
        origin = urlsplit(config.auth_web_origin)
        local = (config.app_env == "local" and origin.scheme == "http"
                 and origin.hostname in {"localhost", "127.0.0.1", "::1"})
        return bool((origin.scheme == "https" or local) and origin.hostname
                    and not (origin.username or origin.password or origin.path
                             or origin.query or origin.fragment)
                    and config.auth_web_origin in config.cors_origins
                    and config.auth_web_origin == f"{origin.scheme}://{origin.netloc}")
    except ValueError:
        return False


def email_available():
    if not all((settings.auth_smtp_host, settings.auth_smtp_username,
                settings.auth_smtp_password.get_secret_value(), settings.auth_email_from,
                settings.auth_web_origin)):
        return False
    try:
        if not valid_web_origin(settings):
            return False
        TypeAdapter(EmailStr).validate_python(settings.auth_email_from)
    except (ValueError, ValidationError):
        return False
    return True


def deliver(email: str, purpose: str, token: str):
    if not email_available():
        return
    path = {"recovery": "/reset-password", "invitation": "/accept-invitation",
            "verification": "/verify-email"}[purpose]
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
