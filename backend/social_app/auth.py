import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

import httpx
from fastapi import HTTPException, Response
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
SESSION_COOKIE = "session"
STATE_COOKIE = "oauth_state"
IDLE_TIMEOUT = timedelta(minutes=60)
ROLES = {"owner", "instructor"}


@dataclass(frozen=True)
class User:
    email: str
    role: str


class IdTokenVerifier(Protocol):
    def verify(self, id_token: str) -> dict: ...


class GoogleOAuth:
    """The Google sign-in exchange. The ID token is verified against Google's keys and the client id, so a
    token minted for another app is refused."""

    def __init__(self, client_id: str, client_secret: str, redirect_uri: str, http: httpx.Client,
                 verifier: IdTokenVerifier):
        self._client_id = client_id
        self._client_secret = client_secret
        self._redirect_uri = redirect_uri
        self._http = http
        self._verifier = verifier

    def authorization_url(self, state: str) -> str:
        query = httpx.QueryParams({
            "client_id": self._client_id, "redirect_uri": self._redirect_uri, "response_type": "code",
            "scope": "openid email", "state": state, "prompt": "select_account",
        })
        return f"{GOOGLE_AUTH_URL}?{query}"

    def email_from_code(self, code: str) -> str:
        response = self._http.post(GOOGLE_TOKEN_URL, data={
            "code": code, "client_id": self._client_id, "client_secret": self._client_secret,
            "redirect_uri": self._redirect_uri, "grant_type": "authorization_code",
        })
        if response.status_code >= 400:
            raise HTTPException(status_code=400, detail="sign-in could not be completed")
        claims = self._verifier.verify(response.json()["id_token"])
        if not claims.get("email_verified"):
            raise HTTPException(status_code=403, detail="that Google account's email is not verified")
        return claims["email"].lower()


def allowed_roles(owner_email: str, instructor_email: str) -> dict[str, str]:
    return {owner_email.lower(): "owner", instructor_email.lower(): "instructor"}


class SessionCodec:
    def __init__(self, secret: str):
        self._serializer = URLSafeTimedSerializer(secret, salt="social-app-session")

    def issue(self, user: User, now: datetime) -> str:
        return self._serializer.dumps({"email": user.email, "role": user.role, "at": now.isoformat()})

    def read(self, token: str, now: datetime) -> User | None:
        try:
            data = self._serializer.loads(token, max_age=int(IDLE_TIMEOUT.total_seconds()))
        except (BadSignature, SignatureExpired):
            return None
        last = datetime.fromisoformat(data["at"])
        if now - last > IDLE_TIMEOUT or data["role"] not in ROLES:
            return None
        return User(email=data["email"], role=data["role"])


def set_session(response: Response, codec: SessionCodec, user: User, now: datetime) -> None:
    response.set_cookie(SESSION_COOKIE, codec.issue(user, now), httponly=True, secure=True, samesite="lax",
                        max_age=int(IDLE_TIMEOUT.total_seconds()), path="/")


def clear_session(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/", httponly=True, secure=True, samesite="lax")


def new_state() -> str:
    return secrets.token_urlsafe(24)


def current_user_from(codec: SessionCodec, token: str | None, now: datetime) -> User:
    user = codec.read(token, now) if token else None
    if user is None:
        raise HTTPException(status_code=401, detail="sign in required")
    return user


def require_owner(user: User) -> User:
    if user.role != "owner":
        raise HTTPException(status_code=403, detail="owner only")
    return user

