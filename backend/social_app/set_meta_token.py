"""Store the Meta token, encrypted with TOKEN_ENC_KEY. The token is read from standard input, never from the
command line, so it does not end up in shell history or the process list.

    printf '%s' "$TOKEN" | DATABASE_PATH=... TOKEN_ENC_KEY=... python -m social_app.set_meta_token
"""
import os
import sys

from .db import make_engine, make_session_factory
from .init_db import assert_at_head
from .token_check import store_token
from .config import Settings


def main() -> None:
    settings = Settings.from_env()
    if settings.token_key is None:
        raise SystemExit("TOKEN_ENC_KEY must be set")
    token = sys.stdin.read().strip()
    if not token:
        raise SystemExit("no token on standard input")
    assert_at_head(os.environ["DATABASE_PATH"])
    engine = make_engine(os.environ["DATABASE_PATH"])
    with make_session_factory(engine)() as session:
        store_token(session, settings.token_key, token)
    engine.dispose()
    print("Meta token stored (encrypted)")


if __name__ == "__main__":
    main()
