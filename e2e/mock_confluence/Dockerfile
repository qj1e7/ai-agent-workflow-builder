FROM python:3.14-slim-bookworm@sha256:4d84f2ac464feeb211ba2fdc3e8766446938404b01ab71b16171404119d20b85 AS base
WORKDIR /app
COPY confluence_server.py ./

FROM base AS test
COPY test_confluence_server.py ./
USER nobody
CMD ["python", "-m", "unittest", "-v", "test_confluence_server"]

FROM base AS runtime
ENV PYTHONUNBUFFERED=1
RUN useradd --system --uid 10001 --no-create-home app
USER app
EXPOSE 8400
HEALTHCHECK --interval=2s --timeout=3s --retries=15 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8400/healthz', timeout=2)"]
CMD ["python", "confluence_server.py"]
