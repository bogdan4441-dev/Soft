import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from golden_corpus import CORPUS, write_gdtf


@pytest.fixture
def corpus(tmp_path):
    return {k: write_gdtf(tmp_path, k) for k in CORPUS}


@pytest.fixture
def db():
    from blumaforge.storage.db import Database
    d = Database(":memory:")
    yield d
    d.close()
