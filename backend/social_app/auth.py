import base64
import hashlib
import hmac
import secrets
from dataclasses import dataclass

ROLES = {"owner", "instructor"}
REALM = "Studio posts"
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


class BasicAuth:
    """Two accounts, one per role. Each password is stored only as a salted scrypt hash, in the environment file."""

    def __init__(self, owner_email: str, owner_hash: str, instructor_email: str, instructor_hash: str):
        self._accounts = {
            owner_email.lower(): (owner_hash, "owner"),
            instructor_email.lower(): (instructor_hash, "instructor"),
        }

    def authenticate(self, authorization: str | None) -> User | None:
        if not authorization or not authorization.startswith("Basic "):
            return None
        try:
            decoded = base64.b64decode(authorization[6:], validate=True).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            return None
        username, _, password = decoded.partition(":")
        account = self._accounts.get(username.strip().lower())
        if account is None or not verify_password(password, account[0]):
            return None
        return User(email=username.strip().lower(), role=account[1])


def require_owner(user: User) -> User:
    if user.role != "owner":
        from fastapi import HTTPException

        raise HTTPException(status_code=403, detail="owner only")
    return user


def new_token() -> str:
    return secrets.token_urlsafe(24)
