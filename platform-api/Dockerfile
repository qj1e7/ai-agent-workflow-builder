FROM ghcr.io/astral-sh/uv:0.12.23@sha256:61d393e44e249f2e4b526b6c7ddcecce245946826e608e11c93ad4f5bba55b21 AS uv

FROM python:3.14-slim-bookworm@sha256:4d84f2ac464feeb211ba2fdc3e8766446938404b01ab71b16171404119d20b85 AS base
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    PATH=/opt/venv/bin:$PATH
WORKDIR /app
COPY pyproject.toml uv.lock ./

FROM base AS test
RUN uv sync --locked --no-install-project
COPY src ./src
COPY tests ./tests
RUN uv sync --locked
USER nobody
CMD ["pytest", "-p", "no:cacheprovider"]

FROM base AS build
RUN uv sync --locked --no-dev --no-install-project
COPY src ./src
RUN uv sync --locked --no-dev --no-editable

FROM python:3.14-slim-bookworm@sha256:4d84f2ac464feeb211ba2fdc3e8766446938404b01ab71b16171404119d20b85 AS runtime
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1
# The app runs from /opt/venv and never installs anything, so the base image's pip goes. Its bundled
# copies of certifi, urllib3, msgpack and setuptools fall behind and show in the container scan.
RUN useradd --system --uid 10001 --no-create-home app \
    && rm -rf /usr/local/bin/pip* /usr/local/lib/python3.14/site-packages/pip /usr/local/lib/python3.14/site-packages/pip-*.dist-info
COPY --from=build /opt/venv /opt/venv
USER app
# 8000 for everyone, WAB_API_URL's port for n8n alone when it is set, and 9464 for Prometheus alone
# when WAB_METRICS_KEY is set (platform_api.serve).
EXPOSE 8000
CMD ["python", "-m", "platform_api.serve"]
