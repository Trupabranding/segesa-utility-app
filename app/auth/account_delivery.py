"""Transactional account email. Never return or log bearer links."""
import asyncio
from datetime import datetime, timezone
import logging
import smtplib
import ssl
from email.message import EmailMessage
from urllib.parse import urlsplit

from pydantic import TypeAdapter, EmailStr, ValidationError
from sqlalchemy import update
from starlette.concurrency import run_in_threadpool

from app.config import settings
from app.database import AsyncSessionLocal
from app.models.account_token import AccountToken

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


def deliver_with_status(email: str, purpose: str, token: str) -> tuple[bool, str | None]:
    """Send a one-time account email over TLS SMTP and return (ok, sanitized_error)."""
    if not email_available():
        return False, "email_unavailable"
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
        return True, None
    except (OSError, smtplib.SMTPException) as exc:
        # SMTP replies can include addresses and message content; never log them.
        logger.warning("Account email delivery failed")
        return False, type(exc).__name__[:128]


def deliver(email: str, purpose: str, token: str) -> bool:
    ok, _ = deliver_with_status(email, purpose, token)
    return ok


async def deliver_and_record(
    token_digest: str,
    email: str,
    purpose: str,
    token: str,
    max_attempts: int = 3,
    retry_delays: tuple[float, ...] = (0.5, 1.5),
    session_factory=None,
) -> bool:
    """Deliver an account email with controlled retries and persist delivery state."""
    attempts = 0
    last_error: str | None = None
    succeeded = False
    for attempt in range(max_attempts):
        attempts += 1
        succeeded, last_error = await run_in_threadpool(deliver_with_status, email, purpose, token)
        if succeeded:
            break
        if attempt < max_attempts - 1:
            delay = retry_delays[min(attempt, len(retry_delays) - 1)] if retry_delays else 0
            if delay > 0:
                await asyncio.sleep(delay)

    factory = session_factory or AsyncSessionLocal
    async with factory() as db:
        values = {
            "delivery_status": "sent" if succeeded else "failed",
            "delivery_attempts": attempts,
            "last_delivery_error": None if succeeded else last_error,
            "delivered_at": datetime.now(timezone.utc) if succeeded else None,
        }
        await db.execute(
            update(AccountToken)
            .where(AccountToken.digest == token_digest)
            .values(**values)
        )
        await db.commit()
    return succeeded
