from sqlalchemy.orm import Session

from .models import AuditEntry, InboxItem, Setting
from .tokens import decrypt, encrypt

TOKEN_SETTING = "meta_token"


class TokenError(Exception):
    pass


def store_token(session: Session, key: bytes, token: str) -> None:
    row = session.get(Setting, TOKEN_SETTING)
    value = encrypt(key, token)
    if row is None:
        session.add(Setting(key=TOKEN_SETTING, value_json=value))
    else:
        row.value_json = value
    session.commit()


def load_token(session: Session, key: bytes) -> str:
    row = session.get(Setting, TOKEN_SETTING)
    if row is None:
        raise TokenError("no Instagram connection: connect the account in the app first")
    return decrypt(key, row.value_json)


def alert_owner(session: Session, detail: str) -> None:
    session.add(InboxItem(kind="owner_alert", source_ref="instagram_token", detail=detail))
    session.add(AuditEntry(actor="system", action="owner_alert", target="instagram_token",
                           detail_json={"detail": detail}))
    session.commit()
