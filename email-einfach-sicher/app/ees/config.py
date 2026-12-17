"""Konfiguration aus Umgebungsvariablen (.env, wird vom Installer erzeugt)."""
import os
from pathlib import Path


class Config:
    def __init__(self) -> None:
        self.data_dir = Path(os.environ.get("EES_DATA", "/data"))
        # Fallback-Adresse, solange im Assistenten noch keine Domain festgelegt wurde
        self.base_url = os.environ.get("EES_BASE_URL", "http://localhost").rstrip("/")
        # Verzeichnis, in das die Caddy-Konfiguration geschrieben wird (Caddy lädt sie automatisch neu)
        self.caddy_dir = Path(os.environ.get("EES_CADDY_DIR", "/caddy"))
        self.secret_key = os.environ.get("EES_SECRET_KEY", "")
        self.setup_code = os.environ.get("EES_SETUP_CODE", "")
        self.clamav_host = os.environ.get("EES_CLAMAV_HOST", "clamav")
        self.clamav_port = int(os.environ.get("EES_CLAMAV_PORT", "3310"))
        # Ports, unter denen der Server lokal lauscht (vom Installer in .env gesetzt)
        self.http_port = int(os.environ.get("EES_HTTP_PORT", "80") or 80)
        self.https_port = int(os.environ.get("EES_HTTPS_PORT", "443") or 443)
        # 0 = Virenscanner wurde nicht installiert (z. B. zu wenig Arbeitsspeicher)
        self.clamav_installed = os.environ.get("EES_CLAMAV", "1") == "1"
        # Nur für Entwicklung/Tests: Mails werden als .eml-Datei abgelegt statt versendet
        self.mail_debug = os.environ.get("EES_MAIL_DEBUG", "") == "1"
        if not self.secret_key:
            raise RuntimeError("EES_SECRET_KEY fehlt (wird von install.sh in .env erzeugt).")

    @property
    def db_path(self) -> Path:
        return self.data_dir / "ees.db"

    @property
    def files_dir(self) -> Path:
        return self.data_dir / "files"

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def branding_dir(self) -> Path:
        return self.data_dir / "branding"

    def ensure_dirs(self) -> None:
        for d in (self.data_dir, self.files_dir, self.uploads_dir, self.branding_dir, self.data_dir / "maildebug"):
            d.mkdir(parents=True, exist_ok=True)


_cfg: Config | None = None


def cfg() -> Config:
    global _cfg
    if _cfg is None:
        _cfg = Config()
    return _cfg


def reset_config() -> None:
    global _cfg
    _cfg = None
