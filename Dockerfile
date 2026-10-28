# mywhoosh-sync: app + automatisch ophalen en uploaden, voor een toestel dat altijd aanstaat (NAS, Raspberry Pi, homeserver)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    M2G_HOME=/data \
    M2G_BIND=0.0.0.0 \
    M2G_PORT=8787 \
    TZ=Europe/Brussels

RUN apt-get update && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 1000 app \
    && mkdir /data && chown app /data

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY m2g ./m2g
RUN pip install --no-cache-dir .

USER app
VOLUME /data
EXPOSE 8787
HEALTHCHECK --interval=5m --timeout=10s --start-period=30s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8787/', timeout=5)"

CMD ["mywhoosh-sync", "daemon"]
