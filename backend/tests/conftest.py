"""测试夹具：用 SQLite 临时库与 mock Redis，在导入应用前就位。"""
import os
import tempfile

import pytest

_DB_DIR = tempfile.mkdtemp(prefix="nozzle-tests-")
_DB_PATH = os.path.join(_DB_DIR, "test.db")
if os.path.exists(_DB_PATH):
    os.remove(_DB_PATH)

os.environ.setdefault("DATABASE_URL", f"sqlite:///{_DB_PATH}")
os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:6390/0")
os.environ.setdefault("JWT_SECRET", "test-secret")
os.environ.setdefault("JWT_ISSUER", "yangfan-18-sand-nozzle")
os.environ.setdefault("ARTIFACTS_DIR", tempfile.mkdtemp(prefix="nozzle-artifacts-"))
os.environ.setdefault("SEED_DEMO", "false")

import src.config.settings as settings  # noqa: E402


class _FakeRedis:
    def ping(self):
        return True

    def pipeline(self):
        class _Pipeline:
            def lpush(self, *args):
                return self

            def ltrim(self, *args):
                return self

            def execute(self):
                return True

        return _Pipeline()


settings.redis = _FakeRedis()

from migrations.bootstrap import migrate  # noqa: E402
from src.config.settings import engine  # noqa: E402

migrate(engine)


class _CommitCapableSession:
    """会话包装：默认持有一个事务；commit 后自动重开，便于跨会话服务调用。"""

    def __init__(self, session):
        self._session = session
        self._session.begin()

    def commit(self):
        self._session.commit()
        self._session.begin()

    def __getattr__(self, item):
        return getattr(self._session, item)

    def close(self):
        session = self._session
        if session.in_transaction():
            session.rollback()
        session.close()


@pytest.fixture()
def db():
    from src.config.settings import Session
    wrapper = _CommitCapableSession(Session())
    try:
        yield wrapper
    finally:
        wrapper.close()


@pytest.fixture(autouse=True)
def _clean_tables():
    """每个测试前清空业务表，保证注册表版本与编号从初始状态开始。"""
    from src.config.settings import Session
    from src.models.account import Account
    from src.models.audit import Event
    from src.models.dataset import Dataset
    from src.models.registry import ConditionLock, NozzleCutover, NozzleRegistry
    from src.models.review import Review
    from src.models.run import Run

    with Session.begin() as session:
        for model in (NozzleCutover, NozzleRegistry, ConditionLock, Review, Run, Dataset, Event, Account):
            session.query(model).delete()
    yield
