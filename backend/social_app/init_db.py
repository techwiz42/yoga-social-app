import os

from .db import create_schema, make_engine


def main() -> None:
    path = os.environ["DATABASE_PATH"]
    engine = make_engine(path)
    create_schema(engine)
    engine.dispose()
    print(f"schema ready at {path}")


if __name__ == "__main__":
    main()
