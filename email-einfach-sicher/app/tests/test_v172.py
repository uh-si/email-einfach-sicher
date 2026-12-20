"""1.7.2: fertiges Docker-Image – Schlüssel und Einrichtungscode werden beim ersten Start erzeugt."""
import os
import re
import stat

from ees.config import AUTO_SECRETS_FILE, Config


def _env(monkeypatch, data, **extra):
    monkeypatch.setenv("EES_DATA", str(data))
    monkeypatch.delenv("EES_SECRET_KEY", raising=False)
    monkeypatch.delenv("EES_SETUP_CODE", raising=False)
    for k, v in extra.items():
        monkeypatch.setenv(k, v)


def test_auto_secrets_created_once_and_kept(tmp_path, monkeypatch):
    _env(monkeypatch, tmp_path / "data", EES_AUTO_SECRETS="1")
    c1 = Config()
    path = tmp_path / "data" / AUTO_SECRETS_FILE
    assert path.exists()
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert len(c1.secret_key) >= 40
    assert re.fullmatch(r"[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}", c1.setup_code)
    c2 = Config()  # Neustart: dieselben Werte
    assert (c2.secret_key, c2.setup_code) == (c1.secret_key, c1.setup_code)


def test_env_wins_over_auto_secrets(tmp_path, monkeypatch):
    _env(monkeypatch, tmp_path / "data", EES_AUTO_SECRETS="1", EES_SECRET_KEY="aus-env", EES_SETUP_CODE="AAAA-BBBB")
    c = Config()
    assert (c.secret_key, c.setup_code) == ("aus-env", "AAAA-BBBB")
    assert not (tmp_path / "data" / AUTO_SECRETS_FILE).exists()


def test_without_auto_secrets_key_is_required(tmp_path, monkeypatch):
    _env(monkeypatch, tmp_path / "data")
    monkeypatch.delenv("EES_AUTO_SECRETS", raising=False)
    try:
        Config()
    except RuntimeError as e:
        assert "EES_SECRET_KEY" in str(e)
    else:
        raise AssertionError("ohne Schlüssel darf die Anwendung nicht starten")
    assert not (tmp_path / "data" / AUTO_SECRETS_FILE).exists()
