# syntax=docker/dockerfile:1.6
# policy-trace — multi-stage Chainguard build (platform standard: distroless, non-root uid 65532).
# Every dependency comes from PyPI, so no Autonomize feed credentials are needed.

# ---- Builder: Chainguard dev image (Wolfi) with uv ----
FROM cgr.dev/chainguard/python:latest-dev AS builder
USER root
COPY --from=ghcr.io/astral-sh/uv:0.7.21 /uv /usr/local/bin/uv
ENV UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PYTHON=python3 \
    UV_CACHE_DIR=/root/.cache/uv
WORKDIR /build
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv export --frozen --no-dev --no-emit-project --format requirements-txt --output-file requirements.txt
RUN --mount=type=cache,target=/root/.cache/uv \
    uv pip install --no-deps --python /usr/bin/python3 --target /build/packages -r requirements.txt
COPY policy_viewer /build/policy_viewer
RUN rm -f /usr/local/bin/uv /usr/local/bin/uvx

# ---- Runtime: Chainguard distroless Python (non-root) ----
FROM cgr.dev/chainguard/python:latest
WORKDIR /app
COPY --from=builder /build/packages /app/packages
COPY --from=builder /build/policy_viewer /app/policy_viewer

# Uploaded policies and rendered PDF pages live in /tmp (an emptyDir in Kubernetes),
# never in the image. Sign-in is required: the app refuses to start on 0.0.0.0 without it.
ENV PYTHONPATH="/app:/app/packages" \
    PATH="/app/packages/bin:${PATH}" \
    HOME=/tmp \
    TMPDIR=/tmp \
    NICEGUI_STORAGE_PATH=/tmp/nicegui \
    MPLCONFIGDIR=/tmp \
    HOST=0.0.0.0 \
    PORT=8080 \
    PV_AUTH=azure
EXPOSE 8080

HEALTHCHECK --interval=15s --timeout=2s --start-period=15s --retries=3 \
    CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=1).status==200 else 1)"]

CMD ["-m", "policy_viewer", "--no-browser"]
