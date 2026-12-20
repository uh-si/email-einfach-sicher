"""Web-Installationsassistent.

Schritt 1 (über http://<Server-IP>): Domain und Zertifikat wählen.
Schritt 2 (über https://<Domain>):   Administratorkonto anlegen.
Danach führt eine Checkliste durch Mailanbindung, Branding und Standardwerte.
"""
import secrets
import shutil

from fastapi import APIRouter, Depends, Form, Request

from .. import caddy, db, restore, settings
from ..config import cfg
from ..security import SESSION_COOKIE, client_ip, create_session, csrf_check, hash_password, limiter, set_cookie
from ..web import redirect, render
from .auth import password_problem, setup_needed

router = APIRouter(dependencies=[Depends(csrf_check)])


def _code_ok(request: Request, code: str) -> str | None:
    if not limiter.hit(f"setup:{client_ip(request)}", 15, 900):
        return "Zu viele Versuche. Bitte 15 Minuten warten."
    if not cfg().setup_code or not secrets.compare_digest(code.strip().upper().encode(), cfg().setup_code.encode()):
        if cfg().auto_secrets:
            return "Der Einrichtungscode ist falsch. Sie finden ihn im Protokoll des Containers (…-app-1)."
        return "Der Einrichtungscode ist falsch. Sie finden ihn in der Ausgabe des Installationsprogramms."
    return None


def _host(request: Request) -> str:
    return (request.headers.get("host") or "").split(":")[0].strip("[]").lower()


def _ports() -> dict:
    return {"http": cfg().http_port, "https": cfg().https_port,
            "public": settings.public_https_port()}


def _on_target(request: Request) -> bool:
    """True, wenn der Assistent bereits über die eingestellte Adresse aufgerufen wird."""
    v = settings.get_all()
    if v["tls_mode"] == "proxy":
        return bool(v["public_url"])
    return bool(v["domain"]) and _host(request) == v["domain"] and request.url.scheme == "https"


@router.get("/setup")
def setup_start(request: Request, step: str = ""):
    if not setup_needed():
        return redirect("/login")
    v = settings.get_all()
    if cfg().auto_secrets and (step == "restore" or (not step and not (v["domain"] or v["public_url"]))):
        return render(request, "setup_choice.html", dropped=restore.list_drop())
    if step == "server" or not (v["domain"] or v["public_url"]):
        return render(request, "setup_server.html", v=v, host=_host(request), scheme=request.url.scheme,
                      ports=_ports())
    return render(request, "setup_admin.html", v=v, on_target=_on_target(request), host=_host(request))


@router.post("/setup/dns-check")
def setup_dns(request: Request, tls_mode: str = Form("auto"), domain: str = Form(""), public_url: str = Form(""),
              acme_email: str = Form(""), public_https_port: str = Form("")):
    if not setup_needed():
        return redirect("/login")
    # Alle Eingaben wieder anzeigen, damit nach der Prüfung nichts verloren geht
    ctx = dict(v=settings.get_all(), host=_host(request), scheme=request.url.scheme, ports=_ports(),
               form_tls=tls_mode, form_domain=domain, form_public_url=public_url, form_email=acme_email,
               form_port=public_https_port or None)
    if tls_mode == "proxy":
        name = caddy.url_host(public_url)
        if caddy.is_ip(name) and public_url.startswith(("http://", "https://")):
            return render(request, "setup_server.html", dns={"ok": True, "ips": [name], "text": (
                f"{name} ist eine IP-Adresse – eine DNS-Prüfung ist nicht nötig. Für den Betrieb mit Empfängern "
                "außerhalb Ihres Netzes empfiehlt sich ein Name wie https://transfer.ihre-domain.de.")}, **ctx)
        if not caddy.valid_domain(name):
            return render(request, "setup_server.html", error="Bitte zuerst die vollständige öffentliche Adresse "
                          "eingeben, z. B. https://transfer.ihre-domain.de", **ctx)
        res = caddy.dns_check(name, None)
        if res["ips"]:
            res["text"] += (" Beim eigenen Reverse-Proxy muss die Adresse auf den Proxy zeigen "
                            "(nicht unbedingt auf diesen Server).")
        return render(request, "setup_server.html", dns=res, **ctx)
    name = domain.strip().lower()
    if not caddy.valid_domain(name):
        return render(request, "setup_server.html", error="Bitte eine gültige Domain eingeben, z. B. "
                      "transfer.ihre-domain.de", **ctx)
    return render(request, "setup_server.html", dns=caddy.dns_check(name, _host(request)), **ctx)


@router.post("/setup/server")
def setup_server(request: Request, setup_code: str = Form(""), tls_mode: str = Form("auto"),
                 domain: str = Form(""), acme_email: str = Form(""), public_url: str = Form(""),
                 public_https_port: int = Form(0)):
    if not setup_needed():
        return redirect("/login")
    v = settings.get_all()
    ctx = dict(v=v, host=_host(request), scheme=request.url.scheme, form_domain=domain, form_email=acme_email,
               form_public_url=public_url, form_tls=tls_mode, form_port=public_https_port)
    err = _code_ok(request, setup_code)
    domain = domain.strip().lower()
    public_https_port = public_https_port or cfg().https_port
    if not err:
        if tls_mode == "auto":
            if not caddy.valid_domain(domain):
                err = "Bitte eine gültige Domain eingeben, z. B. transfer.ihre-domain.de"
            elif not 0 < public_https_port < 65536:
                err = "Bitte einen gültigen HTTPS-Port angeben (1-65535)."
            elif acme_email and not caddy.valid_email(acme_email.strip()):
                err = "Bitte eine gültige E-Mail-Adresse für Let's Encrypt angeben (oder leer lassen)."
        elif tls_mode == "proxy":
            if not public_url.startswith(("https://", "http://")):
                err = "Bitte die vollständige öffentliche Adresse angeben, z. B. https://transfer.ihre-domain.de"
            else:
                domain = caddy.url_host(public_url)
                if not caddy.valid_domain(domain) and not caddy.is_ip(domain):
                    err = "Die öffentliche Adresse enthält keinen gültigen Servernamen."
        else:
            err = "Unbekannte Auswahl."
    if err:
        return render(request, "setup_server.html", error=err, ports=_ports(), **ctx)
    settings.set_many({"tls_mode": tls_mode, "domain": domain, "acme_email": acme_email.strip(),
                       "public_url": public_url.strip().rstrip("/") if tls_mode == "proxy" else "",
                       "public_https_port": public_https_port if tls_mode == "auto" else 0})
    host = _host(request)
    written = caddy.write(setup_ip=host if caddy.is_ip(host) else None)
    dns = caddy.dns_check(domain, host) if tls_mode == "auto" else None
    return render(request, "setup_server_done.html", v=settings.get_all(), target=settings.base_url() + "/setup",
                  dns=dns, written=written, host=host,
                  host_port=f":{cfg().http_port}" if cfg().http_port != 80 else "")


@router.post("/setup/admin")
def setup_admin(request: Request, setup_code: str = Form(""), name: str = Form(""), email: str = Form(""),
                password: str = Form(""), password2: str = Form(""), org_name: str = Form("")):
    if not setup_needed():
        return redirect("/login")
    v = settings.get_all()
    err = _code_ok(request, setup_code)
    if not err:
        if not name.strip() or "@" not in email:
            err = "Bitte Name und E-Mail-Adresse angeben."
        elif password != password2:
            err = "Die Passwörter stimmen nicht überein."
        else:
            err = password_problem(password)
    if err:
        return render(request, "setup_admin.html", v=v, error=err, name=name, email=email, org_name=org_name,
                      on_target=_on_target(request), host=_host(request))
    uid = db.run("INSERT INTO users(email, name, pw_hash, is_admin, created_at) VALUES (?,?,?,1,?)",
                 email.strip().lower(), name.strip(), hash_password(password), db.now())
    initial = {"org_name": org_name.strip(), "system_sender": email.strip().lower()}
    if org_name.strip() and settings.get("brand_name") == settings.DEFAULT_BRAND:
        initial["brand_name"] = org_name.strip()[:40]  # Name (Familie, Verein, Firma) als Name im Logo
    settings.set_many(initial)
    caddy.write()  # Zugriff über die IP-Adresse wieder entfernen
    resp = redirect("/admin/system", "Willkommen! Arbeiten Sie jetzt die Checkliste zur Einrichtung ab.")
    set_cookie(resp, request, SESSION_COOKIE, create_session(uid, request, mfa_ok=True))
    return resp


# ------------------------------------------------------------------ Wiederherstellung (nur fertiges Docker-Image)

def _restore_allowed() -> bool:
    return cfg().auto_secrets and setup_needed()


@router.post("/setup/restore")
def setup_restore(request: Request, setup_code: str = Form(""), name: str = Form("")):
    if not _restore_allowed():
        return redirect("/login")
    err = _code_ok(request, setup_code)
    if not err:
        try:
            info = restore.stage(cfg().data_dir, restore.drop_file(name))
        except restore.RestoreError as e:
            err = str(e)
    if err:
        return render(request, "setup_choice.html", error=err, dropped=restore.list_drop())
    restore.restart_soon(3)
    return render(request, "setup_restore_done.html", info=info)


@router.put("/setup/restore-upload")
async def setup_restore_upload(request: Request):
    from fastapi.concurrency import run_in_threadpool
    from fastapi.responses import JSONResponse
    if not await run_in_threadpool(_restore_allowed):
        return JSONResponse({"error": "Die Einrichtung ist bereits abgeschlossen."}, status_code=403)
    err = _code_ok(request, request.headers.get("x-setup-code", ""))
    if err:
        return JSONResponse({"error": err}, status_code=403)
    d = cfg().data_dir
    target = restore.upload_path(d)
    try:
        size = int(request.headers.get("content-length") or 0)
        free = shutil.disk_usage(d).free
        if size and size * 2 + 200 * 1024 * 1024 > free:
            return JSONResponse({"error": "Nicht genug Speicherplatz auf dem NAS (benötigt etwa das Doppelte der Sicherung)."},
                                status_code=507)
        with open(target, "wb") as f:
            async for chunk in request.stream():
                f.write(chunk)
        info = await run_in_threadpool(restore.stage, cfg().data_dir, target)
    except restore.RestoreError as e:
        target.unlink(missing_ok=True)
        return JSONResponse({"error": str(e)}, status_code=400)
    except OSError:
        target.unlink(missing_ok=True)
        return JSONResponse({"error": "Die Datei konnte nicht gespeichert werden. Ist genug Speicherplatz frei?"},
                            status_code=507)
    except Exception:
        target.unlink(missing_ok=True)
        raise
    restore.restart_soon(3)
    return JSONResponse({"ok": True, "version": info["version"]})


@router.get("/setup/restore-done")
def setup_restore_done(request: Request, v: str = ""):
    return render(request, "setup_restore_done.html", info={"version": v[:20] or "?"})
