import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DATA_SOURCE", "sample")
os.environ.setdefault("ADMIN_TOKEN", "test-token")


@pytest.fixture(scope="session")
def demo_engine(tmp_path_factory):
    from tipcheck import db
    from tipcheck import demo

    tmp = tmp_path_factory.mktemp("demo")
    demo.DEMO_LEDGER = tmp / "ledger"
    eng = db.get_engine(f"sqlite:///{tmp / 'test.db'}")
    db.set_engine(eng)
    demo.build_demo(days=160, n_stocks=160, seed=3, engine=eng)
    return eng
