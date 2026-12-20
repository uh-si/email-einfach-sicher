"""Konfiguration aus Umgebungsvariablen (.env, wird vom Installer erzeugt)."""
import os
import secrets
from pathlib import Path

# Für das fertige Docker-Image (z. B. Synology): Gibt es keine .env von install.sh, werden Hauptschlüssel und
# Einrichtungscode beim ersten Start erzeugt und im Datenordner gespeichert.
AUTO_SECRETS_FILE = ".secrets.env"


def write_auto_secrets(data_dir: Path, key: str, code: str) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / AUTO_SECRETS_FILE
    tmp = data_dir / (AUTO_SECRETS_FILE + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write("# email. einfach. sicher. – automatisch erzeugt. Enthält den Hauptschlüssel: sicher aufbewahren!\n")
        f.write(f"EES_SECRET_KEY={key}\nEES_SETUP_CODE={code}\n")
    tmp.replace(path)


def _auto_secrets(data_dir: Path) -> dict:
    path = data_dir / AUTO_SECRETS_FILE
    vals: dict = {}
    if path.exists():
        for line in path.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                vals[k.strip()] = v.strip()
    if not vals.get("EES_SECRET_KEY") or not vals.get("EES_SETUP_CODE"):
        code = secrets.token_hex(6).upper()
        vals.setdefault("EES_SECRET_KEY", secrets.token_urlsafe(48))
        if not vals.get("EES_SETUP_CODE"):
            vals["EES_SETUP_CODE"] = "-".join(code[i:i + 4] for i in range(0, 12, 4))
        write_auto_secrets(data_dir, vals["EES_SECRET_KEY"], vals["EES_SETUP_CODE"])
    return vals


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
        self.auto_secrets = not self.secret_key and os.environ.get("EES_AUTO_SECRETS", "") == "1"
        if self.auto_secrets:
            from .restore import apply_pending  # vorbereitete Wiederherstellung vor dem ersten Datenbankzugriff übernehmen
            apply_pending(self.data_dir)
            auto = _auto_secrets(self.data_dir)
            self.secret_key = auto["EES_SECRET_KEY"]
            self.setup_code = self.setup_code or auto["EES_SETUP_CODE"]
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
