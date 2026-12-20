FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    EES_DATA=/data \
    EES_CADDY_DIR=/caddy \
    XDG_CACHE_HOME=/tmp/.cache

RUN apt-get update \
 && apt-get install -y --no-install-recommends tzdata \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --uid 1000 --create-home app

# PDF-Erzeugung für Dokumente (WeasyPrint: Pango/HarfBuzz/Fontconfig) und Schriften, die zu Arial, Times New Roman,
# Courier New (Liberation), Calibri (Carlito) und Cambria (Caladea) maßgleich sind. Eigener Schritt: Ist der Paketserver
# nicht erreichbar, läuft das Update trotzdem durch – nur die PDF-Erzeugung meldet dann, dass sie nicht verfügbar ist.
RUN (apt-get update \
     && apt-get install -y --no-install-recommends libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 fontconfig \
        fonts-liberation fonts-crosextra-carlito fonts-crosextra-caladea fonts-dejavu-core \
     && fc-cache -f) \
 || echo "WARNUNG: Bibliotheken für die PDF-Erzeugung konnten nicht installiert werden (Paketserver nicht erreichbar?)."; \
 rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt constraints.txt ./
RUN pip install --no-cache-dir -r requirements.txt -c constraints.txt
COPY ees ./ees
COPY entrypoint.sh /usr/local/bin/ees-entrypoint
RUN chmod 755 /usr/local/bin/ees-entrypoint

USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=4)"
ENTRYPOINT ["/usr/local/bin/ees-entrypoint"]
# Ein Worker: entsperrte Schluessel werden nur im Arbeitsspeicher gehalten.
CMD ["uvicorn", "ees.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", \
     "--proxy-headers", "--forwarded-allow-ips", "*", "--timeout-keep-alive", "75", "--no-server-header"]
