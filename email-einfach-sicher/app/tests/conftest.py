import os
import shutil
import tempfile

import pytest

_tmp = tempfile.mkdtemp(prefix="cm-test-")
os.environ.update(EES_DATA=os.path.join(_tmp, "data"), EES_SECRET_KEY="test-secret",
                  EES_SETUP_CODE="SETUP-123", EES_MAIL_DEBUG="1", EES_CLAMAV_HOST="127.0.0.1",
                  EES_CLAMAV_PORT="1", EES_CADDY_DIR=os.path.join(_tmp, "caddy"))
os.makedirs(os.environ["EES_CADDY_DIR"], exist_ok=True)


@pytest.fixture(scope="session")
def tmpdir_root():
    yield _tmp
    shutil.rmtree(_tmp, ignore_errors=True)


@pytest.fixture(scope="session", autouse=True)
def _database(tmpdir_root):
    """Datenbank anlegen – damit auch einzelne Testdateien für sich laufen."""
    from ees import db
    from ees.config import cfg
    cfg().ensure_dirs()
    db.init_db()
    yield
