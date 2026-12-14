"""PostgreSQL and local TLS SMTP integration tests for account lifecycle flows."""
import asyncio
import base64
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import ipaddress
import os
import socket
import ssl
import threading
from uuid import uuid4

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from httpx import AsyncClient
import pytest
import pytest_asyncio
from sqlalchemy import delete, func, select


def _db_configured() -> bool:
    url = os.environ.get("DATABASE_URL", "")
    return url.startswith("postgresql")


pytestmark = pytest.mark.skipif(
    not _db_configured(),
    reason="PostgreSQL DATABASE_URL not configured for integration tests",
)


def _digest(token: str) -> str:
    return sha256(token.encode("utf-8")).hexdigest()


def _generate_self_signed_cert(tmp_path):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")])
    now = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(hours=1))
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ipaddress.IPv4Address("127.0.0.1"))]),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    cert_path = tmp_path / "smtp-cert.pem"
    key_path = tmp_path / "smtp-key.pem"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption(),
        )
    )
    return str(cert_path), str(key_path)


class _LocalTLSSMTPServer:
    """Minimal controlled TLS SMTP server for testing AUTH PLAIN and delivery retries."""

    def __init__(self, cert_file: str, key_file: str, fail_attempts: int = 0):
        self.fail_attempts = fail_attempts
        self.attempts = 0
        self.messages: list[dict] = []
        self._stop = threading.Event()
        self._ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self._ctx.load_cert_chain(certfile=cert_file, keyfile=key_file)
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(5)
        self._sock.settimeout(0.2)
        self.port = self._sock.getsockname()[1]
        self._thread = threading.Thread(target=self._serve, daemon=True)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, exc_type, exc, tb):
        self._stop.set()
        self._thread.join(timeout=2)
        self._sock.close()

    def _serve(self):
        while not self._stop.is_set():
            try:
                raw_conn, _ = self._sock.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            try:
                with self._ctx.wrap_socket(raw_conn, server_side=True) as conn:
                    self._handle_client(conn)
            except OSError:
                pass

    def _handle_client(self, conn: ssl.SSLSocket):
        self.attempts += 1
        f = conn.makefile("rwb")

        def send(line: str):
            f.write((line + "\r\n").encode("utf-8"))
            f.flush()

        send("220 127.0.0.1 ESMTP Test")
        mail_from = None
        rcpt_to: list[str] = []
        while True:
            raw = f.readline()
            if not raw:
                break
            line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
            upper = line.upper()
            if upper.startswith("EHLO") or upper.startswith("HELO"):
                send("250-127.0.0.1")
                send("250 AUTH PLAIN")
            elif upper.startswith("AUTH PLAIN"):
                if self.attempts <= self.fail_attempts:
                    send("535 5.7.8 Authentication credentials invalid")
                    continue
                parts = line.split(" ", 2)
                encoded = parts[2] if len(parts) > 2 else ""
                decoded = base64.b64decode(encoded).decode("utf-8", errors="replace")
                if decoded == "\x00smtp-user\x00smtp-secret":
                    send("235 2.7.0 Authentication successful")
                else:
                    send("535 5.7.8 Authentication credentials invalid")
            elif upper.startswith("MAIL FROM:"):
                mail_from = line.split(":", 1)[1].strip("<> ")
                send("250 2.1.0 Ok")
            elif upper.startswith("RCPT TO:"):
                rcpt_to.append(line.split(":", 1)[1].strip("<> "))
                send("250 2.1.5 Ok")
            elif upper == "DATA":
                send("354 End data with <CR><LF>.<CR><LF>")
                body_lines = []
                while True:
                    dline = f.readline().decode("utf-8", errors="replace").rstrip("\r\n")
                    if dline == ".":
                        break
                    body_lines.append(dline)
                self.messages.append(
                    {"from": mail_from, "to": rcpt_to, "body": "\r\n".join(body_lines)}
                )
                send("250 2.0.0 Ok")
            elif upper == "QUIT":
                send("221 2.0.0 Bye")
                break
            else:
                send("502 5.5.1 Unrecognized command")


@pytest_asyncio.fixture(autouse=True)
async def _dispose_db_pool():
    from app.auth import sessions
    from app.database import engine
    yield
    await engine.dispose()
    if hasattr(sessions.redis, "connection_pool"):
        await sessions.redis.connection_pool.disconnect()


@pytest.fixture
def configured_lifecycle(monkeypatch):
    from pydantic import SecretStr
    from app.auth import account_delivery
    from app.auth.local_store import LocalStore
    import app.api.v1.endpoints.account_access as access

    store = LocalStore()
    monkeypatch.setattr(access, "redis", store)
    monkeypatch.setattr(account_delivery.settings, "app_env", "local")
    monkeypatch.setattr(account_delivery.settings, "auth_smtp_host", "127.0.0.1")
    monkeypatch.setattr(account_delivery.settings, "auth_smtp_port", 465)
    monkeypatch.setattr(account_delivery.settings, "auth_smtp_username", "smtp-user")
    monkeypatch.setattr(account_delivery.settings, "auth_smtp_password", SecretStr("smtp-secret"))
    monkeypatch.setattr(account_delivery.settings, "auth_email_from", "noreply@example.com")
    monkeypatch.setattr(account_delivery.settings, "auth_web_origin", "http://localhost:3000")
    monkeypatch.setattr(account_delivery.settings, "cors_origins", ["http://localhost:3000"])
    # Prevent background SMTP connections during API tests that test DB/HTTP flows.
    async def _noop_deliver(*args, **kwargs):
        return True
    monkeypatch.setattr(access, "deliver_and_record", _noop_deliver)
    return access


@pytest_asyncio.fixture
async def enabled_policy():
    from app.database import AsyncSessionLocal
    from app.models.system_settings import SystemSettings

    async with AsyncSessionLocal() as db:
        row = await db.get(SystemSettings, 1)
        previous = dict(row.value)
        row.value = {
            **previous,
            "password_recovery": True,
            "staff_invitations": True,
        }
        await db.commit()
    try:
        yield
    finally:
        async with AsyncSessionLocal() as db:
            row = await db.get(SystemSettings, 1)
            row.value = previous
            await db.commit()


async def _create_staff_user(
    *,
    role=None,
    verified: bool = True,
    status=None,
):
    from app.auth.jwt import create_access_token, get_password_hash
    from app.auth.sessions import create_session
    from app.database import AsyncSessionLocal
    from app.models.user import User, UserRole, UserStatus

    role = role or UserRole.ADMIN
    status = status or UserStatus.ACTIVE
    email = f"staff-{uuid4().hex}@example.com"
    async with AsyncSessionLocal() as db:
        user = User(
            email=email,
            password_hash=get_password_hash("initial-strong-password-123"),
            name="Test Staff",
            role=role,
            status=status,
            email_verified_at=datetime.now(timezone.utc) if verified else None,
            credential_version=0,
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)
    sid, _ = await create_session()
    token = create_access_token(
        data={
            "sub": str(user.id),
            "email": user.email,
            "role": user.role.value,
            "sid": sid,
            "cv": user.credential_version,
        },
    )
    return user, {"Authorization": f"Bearer {token}", "Host": "127.0.0.1:8000"}


async def _cleanup_emails(*emails: str):
    from app.database import AsyncSessionLocal
    from app.models.account_token import AccountToken
    from app.models.agent import Agent
    from app.models.audit_log import AuditLog
    from app.models.user import User

    lowered = [e.lower() for e in emails]
    async with AsyncSessionLocal() as db:
        user_ids = (
            await db.execute(select(User.id).where(func.lower(User.email).in_(lowered)))
        ).scalars().all()
        if user_ids:
            await db.execute(delete(AuditLog).where(AuditLog.user_id.in_(user_ids)))
            await db.execute(delete(Agent).where(Agent.user_id.in_(user_ids)))
        await db.execute(delete(AccountToken).where(func.lower(AccountToken.email).in_(lowered)))
        if user_ids:
            await db.execute(delete(User).where(User.id.in_(user_ids)))
        await db.commit()


@pytest.mark.asyncio
async def test_concurrent_invitation_acceptance_allows_only_one_winner(
    configured_lifecycle, enabled_policy
):
    from app.database import AsyncSessionLocal
    from app.main import app
    from app.models.account_token import AccountToken
    from app.models.agent import Agent, AgentStatus
    from app.models.user import User, UserRole

    admin, admin_headers = await _create_staff_user(role=UserRole.ADMIN)
    invitee_email = f"inspector-{uuid4().hex}@example.com"
    raw_token = "I" * 43
    try:
        async with AsyncSessionLocal() as db:
            db.add(
                AccountToken(
                    digest=_digest(raw_token),
                    purpose="invitation",
                    email=invitee_email,
                    name="Field Inspector",
                    role="agent",
                    issued_by=admin.id,
                    expires_at=datetime.now(timezone.utc) + timedelta(hours=4),
                )
            )
            await db.commit()

        async with AsyncClient(app=app, base_url="http://127.0.0.1:8000") as client:
            r1, r2 = await asyncio.gather(
                client.post(
                    "/api/v1/auth/invitations/accept",
                    json={"token": raw_token, "new_password": "new-secure-password-123"},
                    headers={"Host": "127.0.0.1:8000"},
                ),
                client.post(
                    "/api/v1/auth/invitations/accept",
                    json={"token": raw_token, "new_password": "new-secure-password-456"},
                    headers={"Host": "127.0.0.1:8000"},
                ),
            )

        statuses = sorted([r1.status_code, r2.status_code])
        assert statuses == [200, 400]

        async with AsyncSessionLocal() as db:
            users = (
                await db.execute(select(User).where(func.lower(User.email) == invitee_email))
            ).scalars().all()
            assert len(users) == 1
            assert users[0].role == UserRole.AGENT
            assert users[0].email_verified_at is not None
            assert users[0].credential_version == 1

            agents = (
                await db.execute(select(Agent).where(Agent.user_id == users[0].id))
            ).scalars().all()
            assert len(agents) == 1
            assert agents[0].status == AgentStatus.OFFLINE

            token_row = await db.get(AccountToken, _digest(raw_token))
            assert token_row is not None
            assert token_row.consumed_at is not None
    finally:
        await _cleanup_emails(admin.email, invitee_email)


@pytest.mark.asyncio
async def test_invitation_authorization_resend_and_revoke(
    configured_lifecycle, enabled_policy
):
    from app.database import AsyncSessionLocal
    from app.main import app
    from app.models.account_token import AccountToken
    from app.models.user import UserRole

    admin, admin_headers = await _create_staff_user(role=UserRole.ADMIN)
    manager, manager_headers = await _create_staff_user(role=UserRole.MANAGER)
    invitee_email = f"manager-{uuid4().hex}@example.com"
    try:
        async with AsyncClient(app=app, base_url="http://127.0.0.1:8000") as client:
            forbidden = await client.post(
                "/api/v1/auth/invitations",
                json={"email": invitee_email, "name": "Nope", "role": "manager"},
                headers=manager_headers,
            )
            assert forbidden.status_code == 403

            created = await client.post(
                "/api/v1/auth/invitations",
                json={"email": invitee_email, "name": "Ops Manager", "role": "manager"},
                headers=admin_headers,
            )
            assert created.status_code == 202

            resent = await client.post(
                "/api/v1/auth/invitations/resend",
                json={"email": invitee_email},
                headers=admin_headers,
            )
            assert resent.status_code == 202

            async with AsyncSessionLocal() as db:
                tokens = (
                    await db.execute(
                        select(AccountToken)
                        .where(AccountToken.email == invitee_email)
                        .order_by(AccountToken.created_at.asc())
                    )
                ).scalars().all()
                assert len(tokens) == 2
                assert sum(1 for t in tokens if t.consumed_at is None) == 1

            revoked = await client.post(
                "/api/v1/auth/invitations/revoke",
                json={"email": invitee_email},
                headers=admin_headers,
            )
            assert revoked.status_code == 200

            async with AsyncSessionLocal() as db:
                remaining = (
                    await db.execute(
                        select(AccountToken).where(
                            AccountToken.email == invitee_email,
                            AccountToken.consumed_at.is_(None),
                        )
                    )
                ).scalars().all()
                assert remaining == []
    finally:
        await _cleanup_emails(admin.email, manager.email, invitee_email)


@pytest.mark.asyncio
async def test_recovery_enumeration_protection_and_credential_invalidation(
    configured_lifecycle, enabled_policy
):
    from app.auth.jwt import create_refresh_token
    from app.auth.sessions import create_session
    from app.database import AsyncSessionLocal
    from app.main import app
    from app.models.account_token import AccountToken
    from app.models.user import UserRole

    unverified, _ = await _create_staff_user(role=UserRole.AGENT, verified=False)
    verified, verified_headers = await _create_staff_user(role=UserRole.AGENT, verified=True)
    missing_email = f"missing-{uuid4().hex}@example.com"
    refresh_sid, refresh_jti = await create_session()
    stale_refresh = create_refresh_token(
        data={
            "sub": str(verified.id),
            "email": verified.email,
            "role": "agent",
            "sid": refresh_sid,
            "jti": refresh_jti,
            "cv": 0,
        },
    )

    try:
        async with AsyncClient(app=app, base_url="http://127.0.0.1:8000") as client:
            for target in (missing_email, unverified.email, verified.email):
                resp = await client.post(
                    "/api/v1/auth/recovery/request",
                    json={"email": target},
                    headers={"Host": "127.0.0.1:8000"},
                )
                assert resp.status_code == 202
                assert resp.json() == {"success": True, "message": "If eligible, instructions will be sent."}

        # Background send_recovery runs after response; run directly to verify DB gating.
        await configured_lifecycle.send_recovery(unverified.email)
        await configured_lifecycle.send_recovery(missing_email)
        async with AsyncSessionLocal() as db:
            count_unverified = (
                await db.execute(select(func.count(AccountToken.digest)).where(AccountToken.email == unverified.email))
            ).scalar_one()
            assert count_unverified == 0

        # Issue an explicit recovery token, verify credential_version mismatch & valid reset.
        raw_recovery = "R" * 43
        async with AsyncSessionLocal() as db:
            db.add(
                AccountToken(
                    digest=_digest(raw_recovery),
                    purpose="recovery",
                    email=verified.email,
                    user_id=verified.id,
                    credential_version=0,
                    expires_at=datetime.now(timezone.utc) + timedelta(minutes=15),
                )
            )
            await db.commit()

        async with AsyncClient(app=app, base_url="http://127.0.0.1:8000") as client:
            ok = await client.post(
                "/api/v1/auth/recovery/confirm",
                json={"token": raw_recovery, "new_password": "brand-new-password-123"},
                headers={"Host": "127.0.0.1:8000"},
            )
            assert ok.status_code == 200

            # Replay must fail.
            replay = await client.post(
                "/api/v1/auth/recovery/confirm",
                json={"token": raw_recovery, "new_password": "another-password-123"},
                headers={"Host": "127.0.0.1:8000"},
            )
            assert replay.status_code == 400

            # Previously issued access and refresh tokens (ver=0) must now be rejected.
            me_resp = await client.get("/api/v1/auth/me", headers=verified_headers)
            assert me_resp.status_code == 401

            refresh_resp = await client.post(
                "/api/v1/auth/refresh",
                json={"refresh_token": stale_refresh},
                headers={"Host": "127.0.0.1:8000"},
            )
            assert refresh_resp.status_code == 401
    finally:
        await _cleanup_emails(unverified.email, verified.email, missing_email)


@pytest.mark.asyncio
async def test_email_verification_and_expired_token_cleanup(
    configured_lifecycle, enabled_policy
):
    from app.database import AsyncSessionLocal
    from app.main import app
    from app.models.account_token import AccountToken
    from app.models.user import UserRole

    admin, admin_headers = await _create_staff_user(role=UserRole.ADMIN, verified=True)
    staff, staff_headers = await _create_staff_user(role=UserRole.MANAGER, verified=False)
    raw_verify = "V" * 43
    raw_old_expired = "E" * 43
    try:
        async with AsyncClient(app=app, base_url="http://127.0.0.1:8000") as client:
            status_before = await client.get("/api/v1/auth/email/verification/status", headers=staff_headers)
            assert status_before.status_code == 200
            assert status_before.json() == {"verified": False}

            async with AsyncSessionLocal() as db:
                db.add_all([
                    AccountToken(
                        digest=_digest(raw_verify),
                        purpose="verification",
                        email=staff.email,
                        user_id=staff.id,
                        credential_version=staff.credential_version,
                        expires_at=datetime.now(timezone.utc) + timedelta(minutes=30),
                    ),
                    AccountToken(
                        digest=_digest(raw_old_expired),
                        purpose="verification",
                        email=staff.email,
                        user_id=staff.id,
                        credential_version=staff.credential_version,
                        expires_at=datetime.now(timezone.utc) - timedelta(days=10),
                    ),
                ])
                await db.commit()

            confirmed = await client.post(
                "/api/v1/auth/email/verification/confirm",
                json={"token": raw_verify},
                headers=staff_headers,
            )
            assert confirmed.status_code == 200
            assert confirmed.json() == {"verified": True}

            status_after = await client.get("/api/v1/auth/email/verification/status", headers=staff_headers)
            assert status_after.json() == {"verified": True}

            cleanup = await client.post(
                "/api/v1/auth/tokens/cleanup?retention_days=7",
                headers=admin_headers,
            )
            assert cleanup.status_code == 200
            assert cleanup.json()["deleted"] >= 1

            async with AsyncSessionLocal() as db:
                assert await db.get(AccountToken, _digest(raw_old_expired)) is None
                assert await db.get(AccountToken, _digest(raw_verify)) is not None
    finally:
        await _cleanup_emails(admin.email, staff.email)


@pytest.mark.asyncio
async def test_controlled_local_tls_smtp_delivery_and_retries(
    configured_lifecycle, tmp_path, monkeypatch
):
    from app.auth import account_delivery
    from app.database import AsyncSessionLocal
    from app.models.account_token import AccountToken
    from app.models.user import UserRole

    cert_file, key_file = _generate_self_signed_cert(tmp_path)
    real_create_default_context = ssl.create_default_context
    monkeypatch.setattr(
        account_delivery.ssl,
        "create_default_context",
        lambda *args, **kwargs: real_create_default_context(cafile=cert_file),
    )

    user, _ = await _create_staff_user(role=UserRole.AGENT, verified=False)
    raw_token_retry = "S" * 43
    raw_token_fail = "F" * 43
    try:
        async with AsyncSessionLocal() as db:
            db.add_all([
                AccountToken(
                    digest=_digest(raw_token_retry),
                    purpose="verification",
                    email=user.email,
                    user_id=user.id,
                    credential_version=0,
                    expires_at=datetime.now(timezone.utc) + timedelta(minutes=30),
                ),
                AccountToken(
                    digest=_digest(raw_token_fail),
                    purpose="verification",
                    email=user.email,
                    user_id=user.id,
                    credential_version=0,
                    expires_at=datetime.now(timezone.utc) + timedelta(minutes=30),
                ),
            ])
            await db.commit()

        # Case 1: Transient auth failure on attempt 1, succeeds on attempt 2.
        with _LocalTLSSMTPServer(cert_file, key_file, fail_attempts=1) as smtp:
            monkeypatch.setattr(account_delivery.settings, "auth_smtp_port", smtp.port)
            ok = await account_delivery.deliver_and_record(
                _digest(raw_token_retry),
                user.email,
                "verification",
                raw_token_retry,
                max_attempts=3,
                retry_delays=(0.01,),
            )
            assert ok is True
            assert len(smtp.messages) == 1
            assert smtp.messages[0]["to"] == [user.email]
            import email as std_email
            decoded_body = std_email.message_from_string(smtp.messages[0]["body"]).get_payload(decode=True).decode("utf-8")
            assert f"http://localhost:3000/verify-email#token={raw_token_retry}" in decoded_body

        async with AsyncSessionLocal() as db:
            row = await db.get(AccountToken, _digest(raw_token_retry))
            assert row.delivery_status == "sent"
            assert row.delivery_attempts == 2
            assert row.last_delivery_error is None
            assert row.delivered_at is not None

        # Case 2: Persistent auth failure exhausts retries and records sanitized error.
        with _LocalTLSSMTPServer(cert_file, key_file, fail_attempts=5) as smtp:
            monkeypatch.setattr(account_delivery.settings, "auth_smtp_port", smtp.port)
            ok = await account_delivery.deliver_and_record(
                _digest(raw_token_fail),
                user.email,
                "verification",
                raw_token_fail,
                max_attempts=3,
                retry_delays=(0.01,),
            )
            assert ok is False
            assert len(smtp.messages) == 0

        async with AsyncSessionLocal() as db:
            row = await db.get(AccountToken, _digest(raw_token_fail))
            assert row.delivery_status == "failed"
            assert row.delivery_attempts == 3
            assert row.last_delivery_error == "SMTPAuthenticationError"
            assert row.delivered_at is None
    finally:
        await _cleanup_emails(user.email)
