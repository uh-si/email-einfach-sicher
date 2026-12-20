"""Einstiegspunkt der Anwendung."""
import asyncio
import os
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import __version__, caddy, db, services
from .config import cfg
from .routes import admin, auth, documents, letterheads, portal, scans, serial, setup, signing, user
from .security import BodyLimitMiddleware, CSRFError, SecurityMiddleware
from .web import Forbidden, LoginRequired, NotFound, render

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("ees")


async def _cleanup_loop() -> None:
    while True:
        try:
            await run_in_threadpool(services.cleanup)
        except Exception:  # noqa: BLE001 – der Aufräumdienst darf nie dauerhaft ausfallen
            log.exception("Aufräumen fehlgeschlagen")
        await asyncio.sleep(600)


@asynccontextmanager
async def lifespan(app: FastAPI):
    cfg().ensure_dirs()
    db.init_db()
    if cfg().auto_secrets:
        from . import restore as _restore
        _restore.cleanup_temp(cfg().data_dir)   # Reste abgebrochener Sicherungen/Uploads
        try:
            info = _restore.finish_after_start(cfg().data_dir, cfg().caddy_dir)
            if info is not None:
                log.warning("Wiederherstellung abgeschlossen. Anmeldung mit den Zugangsdaten aus der Sicherung.")
        except Exception:
            log.exception("Nacharbeiten der Wiederherstellung fehlgeschlagen")
    from . import settings as _settings
    _settings.apply_timezone()
    from . import letterheads as _lh
    try:
        _lh.migrate_legacy()
    except Exception:  # darf den Start nie verhindern
        log.exception("Übernahme des bisherigen Briefpapiers fehlgeschlagen")
    if not (cfg().caddy_dir / "Caddyfile").exists():
        caddy.write()
    task = asyncio.create_task(_cleanup_loop())
    log.info("email. einfach. sicher. %s gestartet", __version__)
    if os.environ.get("EES_AUTO_SECRETS", "") == "1":
        try:
            from .routes.auth import setup_needed as _setup_needed
            if _setup_needed():
                # Kurze Einzelzeilen: im Protokoll des Synology Container Managers gut lesbar
                port = os.environ.get("EES_HTTP_PORT", "8080")
                for line in ("=" * 30, "ERSTEINRICHTUNG", "Einrichtungscode:", f"  {cfg().setup_code}",
                             "Im Browser öffnen:", f"  http://<IP-des-NAS>:{port}", "=" * 30):
                    print(line, flush=True)
        except Exception:
            log.exception("Hinweis zur Ersteinrichtung konnte nicht ausgegeben werden")
    yield
    task.cancel()


def create_app() -> FastAPI:
    app = FastAPI(title="email. einfach. sicher.", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None,
                  openapi_url=None)
    app.add_middleware(BodyLimitMiddleware)
    app.add_middleware(SecurityMiddleware)
    app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")
    for r in (setup.router, auth.router, user.router, letterheads.router, documents.router, scans.router,
              signing.router, serial.router, admin.router, portal.router):
        app.include_router(r)

    @app.get("/healthz")
    def healthz():
        return {"ok": True, "version": __version__}

    @app.exception_handler(LoginRequired)
    async def _login(request: Request, exc: LoginRequired):
        if request.url.path.startswith("/api/"):
            return JSONResponse({"error": "Bitte erneut anmelden."}, status_code=401)
        return RedirectResponse(exc.target, status_code=303)

    @app.exception_handler(Forbidden)
    async def _forbidden(request: Request, exc: Forbidden):
        return render(request, "message.html", title="Kein Zugriff",
                      text="Für diese Seite benötigen Sie Administratorrechte.", status_code=403)

    @app.exception_handler(NotFound)
    async def _notfound(request: Request, exc: NotFound):
        return render(request, "message.html", title="Nicht gefunden",
                      text="Die angeforderte Seite existiert nicht.", status_code=404)

    @app.exception_handler(CSRFError)
    async def _csrf(request: Request, exc: CSRFError):
        if request.headers.get("x-csrf-token") is not None or request.url.path.startswith("/api/"):
            return JSONResponse({"error": "Sicherheitsprüfung fehlgeschlagen. Bitte Seite neu laden."},
                                status_code=400)
        return render(request, "message.html", title="Sitzung abgelaufen",
                      text="Die Sicherheitsprüfung ist fehlgeschlagen. Bitte laden Sie die Seite neu und "
                           "versuchen Sie es erneut.", status_code=400, back=True)

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException):
        if exc.status_code == 404:
            return render(request, "message.html", title="Nicht gefunden",
                          text="Die angeforderte Seite existiert nicht.", status_code=404)
        return JSONResponse({"error": exc.detail}, status_code=exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError):
        return render(request, "message.html", title="Ungültige Eingabe",
                      text="Bitte prüfen Sie Ihre Eingaben.", status_code=422, back=True)

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception):
        # Details nur ins Protokoll (docker compose logs app), nie an den Besucher
        log.exception("Unerwarteter Fehler bei %s %s", request.method, request.url.path)
        if request.url.path.startswith("/api/") or "/uploads" in request.url.path:
            return JSONResponse({"error": "Unerwarteter Fehler. Bitte erneut versuchen."}, status_code=500)
        try:
            return render(request, "message.html", title="Unerwarteter Fehler",
                          text="Leider ist ein Fehler aufgetreten. Bitte versuchen Sie es erneut. Bleibt der Fehler "
                               "bestehen, wenden Sie sich an Ihren Administrator (Details stehen im Protokoll).",
                          status_code=500, back=True)
        except Exception:  # noqa: BLE001 – falls schon das Anzeigen scheitert
            return JSONResponse({"error": "Unerwarteter Fehler."}, status_code=500)

    return app


app = create_app()
