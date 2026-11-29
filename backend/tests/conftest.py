import pytest

from social_app.db import create_schema, make_engine, make_session_factory


@pytest.fixture
def session(tmp_path):
    engine = make_engine(tmp_path / "test.db")
    create_schema(engine)
    factory = make_session_factory(engine)
    with factory() as s:
        yield s
    engine.dispose()


@pytest.fixture
def session_factory(tmp_path):
    engine = make_engine(tmp_path / "test.db")
    create_schema(engine)
    yield make_session_factory(engine)
    engine.dispose()


__all__ = ["Session"]
