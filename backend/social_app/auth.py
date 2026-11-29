import base64
import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import datetime

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

ROLES = {"owner", "instructor"}
SESSION_COOKIE = "session"
SESSION_LIFETIME_SECONDS = 12 * 60 * 60
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**14, 8, 1
CLIENT_HEADER = "X-Studio-Client"


@dataclass(frozen=True)
class User:
    email: str
    role: str


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=32)
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt_hex, digest_hex = stored.split("$")
    except ValueError:
        return False
    if scheme != "scrypt":
        return False
    candidate = hashlib.scrypt(password.encode("utf-8"), salt=bytes.fromhex(salt_hex), n=int(n), r=int(r),
                               p=int(p), dklen=32)
    return hmac.compare_digest(candidate, bytes.fromhex(digest_hex))


class Accounts:
    """Two accounts, one per role. Each password is stored only as a salted scrypt hash, in the environment file."""

    def __init__(self, owner_email: str, owner_hash: str, instructor_email: str, instructor_hash: str):
        self._accounts = {
            owner_email.lower(): (owner_hash, "owner"),
            instructor_email.lower(): (instructor_hash, "instructor"),
        }

    def verify(self, email: str, password: str) -> User | None:
        account = self._accounts.get(email.strip().lower())
        if account is None or not verify_password(password, account[0]):
            return None
        return User(email=email.strip().lower(), role=account[1])


class SessionCodec:
    """Signed session cookies. The cookie carries the account and the time it was issued; it expires after twelve
    hours whether or not it is used. Signing key comes from SESSION_SECRET."""

    def __init__(self, secret: str):
        self._serializer = URLSafeTimedSerializer(secret, salt="social-app-session")

    def issue(self, user: User, now: datetime) -> str:
        return self._serializer.dumps({"email": user.email, "role": user.role, "at": now.isoformat()})

    def read(self, token: str | None) -> User | None:
        if not token:
            return None
        try:
            data = self._serializer.loads(token, max_age=SESSION_LIFETIME_SECONDS)
        except (BadSignature, SignatureExpired):
            return None
        if data.get("role") not in ROLES:
            return None
        return User(email=data["email"], role=data["role"])


def require_owner(user: User) -> User:
    if user.role != "owner":
        from fastapi import HTTPException

        raise HTTPException(status_code=403, detail="owner only")
    return user


def new_token() -> str:
    return secrets.token_urlsafe(24)
