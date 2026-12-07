import pytest

from healthdash.db import connect, migrate


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "test.sqlite")
    migrate(c)
    yield c
    c.close()
