# Builds or refreshes the dataset. Only docker-compose.coolify.yml uses this stage.
FROM python:3.13 AS data
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /srv
COPY requirements.txt requirements-dev.txt ./
RUN --mount=type=secret,id=ca if [ -f /run/secrets/ca ]; then export PIP_CERT=/run/secrets/ca; fi; pip install --no-cache-dir -r requirements-dev.txt
COPY app app
COPY pipeline pipeline
COPY evals evals
CMD ["sh", "pipeline/ensure.sh"]

FROM python:3.13-slim AS api
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 TOADO_PLACES=/data/places.db TOADO_APP_DB=/state/app.db
WORKDIR /srv
COPY requirements.txt .
# Behind a TLS-inspecting proxy: docker build --secret id=ca,src=/path/ca.crt .  The file is not kept in the image.
RUN --mount=type=secret,id=ca if [ -f /run/secrets/ca ]; then export PIP_CERT=/run/secrets/ca; fi; pip install --no-cache-dir -r requirements.txt
COPY app app
COPY web web
RUN useradd -r -u 10001 toado && mkdir -p /data /state && chown toado /state
USER toado
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8080/healthz',timeout=4)"
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port 8080 --workers ${WORKERS:-4} --proxy-headers --forwarded-allow-ips \"${TRUSTED_PROXIES:-127.0.0.1}\" --no-access-log --no-server-header"]
