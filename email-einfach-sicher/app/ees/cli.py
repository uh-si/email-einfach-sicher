"""Notfall-Werkzeug fuer Administratoren (auf dem Server ausfuehren).

  cd /opt/email-einfach-sicher
  sudo docker compose exec app python -m ees.cli reset-link  admin@ihre-domain.de   # Link zum Passwort-Setzen
  sudo docker compose exec app python -m ees.cli reset-2fa   admin@ihre-domain.de   # 2FA zuruecksetzen
  sudo docker compose exec app python -m ees.cli unlock      admin@ihre-domain.de   # Login-Sperre aufheben
  sudo docker compose exec app python -m ees.cli list-users
  sudo docker compose exec app python -m ees.cli info             # Status (key=value)
  sudo docker compose exec app python -m ees.cli ports-changed 443 8443
  sudo docker compose exec app python -m ees.cli ip-access 203.0.113.10   # Notfallzugang über IP
  docker compose exec -u 1000 app python -m ees.cli backup [Anzahl]   # nur fertiges Image: Sicherung nach data/sicherungen
"""
import sys

from . import __version__, db, settings
from .config import cfg
from .security import create_user_token


def _drop_root() -> None:
    """Im fertigen Image läuft „docker compose exec“ als root: Dateien sollen trotzdem dem Benutzer app gehören."""
    import os
    if os.getuid() == 0 and os.environ.get("EES_AUTO_SECRETS") == "1":
        try:
            os.setgroups([])
            os.setgid(1000)
            os.setuid(1000)
        except OSError:
            print("Hinweis: Bitte mit „docker compose exec -u 1000 app …“ aufrufen.")
            raise SystemExit(1)


def main(argv: list[str]) -> int:
    _drop_root()
    cfg().ensure_dirs()
    db.init_db()
    if len(argv) < 1:
        print(__doc__)
        return 1
    cmd = argv[0]
    if cmd == "info":
        v = settings.get_all()
        users = db.one("SELECT COUNT(*) AS n FROM users")["n"]
        print(f"app_version={__version__}")
        print(f"setup_done={1 if users else 0}")
        print(f"users={users}")
        print(f"domain={v['domain']}")
        print(f"tls_mode={v['tls_mode']}")
        print(f"base_url={settings.base_url() if v['domain'] or v['public_url'] else ''}")
        print(f"public_https_port={settings.public_https_port(v)}")
        print(f"brand_name={v['brand_name']}")
        return 0
    if cmd == "ports-changed" and len(argv) == 3:
        # Server-Ports wurden geändert: gespeicherten öffentlichen Port mitziehen,
        # sofern er bisher dem alten Server-Port entsprach.
        old, new = int(argv[1]), int(argv[2])
        if settings.get("public_https_port") in (0, old):
            settings.set_("public_https_port", new)
        from . import caddy
        caddy.write()
        print(f"public_https_port={settings.public_https_port()}")
        return 0
    if cmd == "ip-access" and len(argv) == 2:
        # Notfall: Weboberfläche zusätzlich über http://<IP> erreichbar machen (z. B. nach falscher Domain).
        # Wird beim nächsten Speichern der Server-Einstellungen automatisch wieder entfernt.
        from . import caddy
        if not caddy.is_ip(argv[1]):
            print("Bitte eine IP-Adresse angeben.")
            return 1
        caddy.write(setup_ip=argv[1])
        print(f"Zugang über http://{'[' + argv[1] + ']' if ':' in argv[1] else argv[1]} ist freigeschaltet.")
        return 0
    if cmd == "backup":
        # Fertiges Docker-Image (NAS): Sicherung vor automatischen Updates. Auf Ubuntu übernimmt das backup.sh.
        from . import restore
        if not cfg().auto_secrets:
            print("Nur im fertigen Docker-Image verfügbar – auf dem Server bitte backup.sh verwenden.")
            return 1
        keep = int(argv[1]) if len(argv) > 1 and argv[1].isdigit() else 7
        out = restore.auto_backup(cfg().data_dir, cfg().caddy_dir, keep=keep, secret_key=cfg().secret_key,
                                  setup_code=cfg().setup_code, https_port=settings.public_https_port(),
                                  version=__version__)
        print(f"BACKUP_FILE={out}")
        return 0
    if cmd == "list-users":
        for u in db.all_("SELECT * FROM users ORDER BY id"):
            print(f"{u['email']:40} {'Admin' if u['is_admin'] else 'Benutzer':9} "
                  f"{'aktiv' if u['active'] else 'deaktiviert':12} 2FA={'ja' if u['totp_enabled'] else 'nein'}")
        return 0
    if len(argv) < 2:
        print(__doc__)
        return 1
    user = db.one("SELECT * FROM users WHERE email=? COLLATE NOCASE", argv[1])
    if not user:
        print(f"Benutzer {argv[1]} nicht gefunden.")
        return 1
    if cmd == "reset-link":
        tok = create_user_token(user["id"], "reset", 2)
        print(f"Link (2 Stunden gültig):\n  {settings.base_url()}/set-password/{tok}")
    elif cmd == "reset-2fa":
        db.run("UPDATE users SET totp_enabled=0, totp_secret=NULL WHERE id=?", user["id"])
        print("Zwei-Faktor-Anmeldung zurückgesetzt.")
    elif cmd == "unlock":
        db.run("UPDATE users SET locked_until=0, failed_logins=0, active=1 WHERE id=?", user["id"])
        print("Sperre aufgehoben.")
    else:
        print(__doc__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
