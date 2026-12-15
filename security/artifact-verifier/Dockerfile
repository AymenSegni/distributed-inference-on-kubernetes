# di-artifact-verifier: the fetch-and-verify init container image.
# Form: composed for DI-OPERATE-01. Validation status: built for linux/arm64 and
# run as an init container on the CPU lab, 15 December 2026; the Python package
# it installs is tested offline by tests/.
# Base images pinned by index digest, looked up with `crane digest` on 14 December 2026:
#   docker.io/library/python:3.12.16-slim-bookworm
#   ghcr.io/astral-sh/uv:0.9.16
FROM ghcr.io/astral-sh/uv:0.9.16@sha256:ae9ff79d095a61faf534a882ad6378e8159d2ce322691153d68d2afac7422840 AS uv

FROM docker.io/library/python:3.12.16-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN uv sync --frozen --no-dev

FROM docker.io/library/python:3.12.16-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64
COPY --from=build /app /app
ENV PATH=/app/.venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1
USER 65532:65532
ENTRYPOINT ["di-artifact-verifier"]
