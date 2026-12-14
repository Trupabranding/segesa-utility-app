from datetime import datetime, timedelta, timezone
from uuid import UUID
from jose import JWTError, jwt
from passlib.context import CryptContext
from app.config import settings
from app.schemas.user import TokenData
from app.models.user import UserRole

# Password hashing
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a password against its hash."""
    return pwd_context.verify(plain_password, hashed_password)


def get_password_hash(password: str) -> str:
    """Hash a password."""
    return pwd_context.hash(password)


def issue_token(data: dict, token_type: str, lifetime: timedelta) -> str:
    now = datetime.now(timezone.utc)
    claims = {
        **data,
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "iat": int(now.timestamp()),
        "nbf": int(now.timestamp()),
        "exp": int((now + lifetime).timestamp()),
        "type": token_type,
    }
    return jwt.encode(claims, settings.secret_key, algorithm=settings.algorithm)


def create_access_token(data: dict, expires_delta: timedelta | None = None) -> str:
    lifetime = expires_delta or timedelta(minutes=settings.access_token_expire_minutes)
    return issue_token(data, "access", lifetime)


def create_refresh_token(data: dict) -> str:
    return issue_token(data, "refresh", timedelta(days=settings.refresh_token_expire_days))


def verify_token(token: str, expected_type: str) -> TokenData | None:
    try:
        claims = jwt.decode(
            token,
            settings.secret_key,
            algorithms=[settings.algorithm],
            issuer=settings.jwt_issuer,
            audience=settings.jwt_audience,
            options={f"require_{claim}": True for claim in ("iss", "aud", "sub", "iat", "nbf", "exp")},
        )
        if claims.get("type") != expected_type:
            return None
        if any(type(claims[name]) is not int for name in ("iat", "nbf", "exp")):
            return None
        now = int(datetime.now(timezone.utc).timestamp())
        if not claims["iat"] <= claims["nbf"] <= now < claims["exp"]:
            return None
        session_id = claims["sid"]
        if not isinstance(session_id, str) or UUID(session_id).hex != session_id:
            return None
        refresh_id = claims.get("jti")
        if expected_type == "refresh":
            if not isinstance(refresh_id, str) or UUID(refresh_id).hex != refresh_id:
                return None
        elif "jti" in claims:
            return None
        email = claims["email"]
        if not isinstance(email, str) or not email:
            return None
        version = claims.get('cv', 0)
        if type(version) is not int or version < 0:
            return None
        return TokenData(
            credential_version=version,
            session_id=session_id,
            refresh_id=refresh_id,
            user_id=UUID(claims["sub"]),
            email=email,
            role=UserRole(claims["role"]),
        )
    except (JWTError, KeyError, ValueError, TypeError, AttributeError):
        return None


def verify_access_token(token: str) -> TokenData | None:
    return verify_token(token, "access")


def verify_refresh_token(token: str) -> TokenData | None:
    return verify_token(token, "refresh")
