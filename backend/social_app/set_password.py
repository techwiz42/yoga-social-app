"""Print a scrypt hash of a password read from standard input, for OWNER_PASSWORD_HASH or INSTRUCTOR_PASSWORD_HASH.
The password is never taken from the command line, so it does not end up in shell history.

    python -m social_app.set_password
"""
import getpass
import sys

from .auth import hash_password


def main() -> None:
    if sys.stdin.isatty():
        first = getpass.getpass("password: ")
        if first != getpass.getpass("again: "):
            raise SystemExit("the two entries do not match")
        password = first
    else:
        password = sys.stdin.readline().rstrip("\n")
    if len(password) < 12:
        raise SystemExit("use at least 12 characters")
    print(hash_password(password))


if __name__ == "__main__":
    main()
