# syntax=docker/dockerfile:1.7
#
# Development and test image for quickset.
#
# One image holds the whole test matrix, as two Python environments. Both take
# django-bolt from PyPI:
#
#   /opt/venvs/released   the newest django-bolt that quickset is tested with.
#                         It has native routes, so every tier can run here.
#   /opt/venvs/minimum    the oldest django-bolt that quickset supports. It
#                         has no native routes, so only the Python tiers can
#                         run here.
#
# The Rust toolchain stays in the image because the native executor of
# quickset is compiled inside the container (see scripts/in-container).

FROM python:3.13-slim

# Keep these three in step with .github/workflows/ci.yml and docs/TESTING.md.
ARG RUST_VERSION=1.99.1
ARG BOLT_RELEASED_VERSION=0.14.0
ARG BOLT_MINIMUM_VERSION=0.13.0

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_ROOT_USER_ACTION=ignore \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    UV_NO_CACHE=1 \
    UV_LINK_MODE=copy \
    RUSTUP_HOME=/opt/rustup \
    CARGO_HOME=/opt/cargo \
    RUSTUP_TOOLCHAIN=${RUST_VERSION} \
    BOLT_RELEASED_VERSION=${BOLT_RELEASED_VERSION} \
    BOLT_MINIMUM_VERSION=${BOLT_MINIMUM_VERSION} \
    PATH=/opt/cargo/bin:${PATH}

# build-essential and cmake: the native executor and oha link and compile C code.
# wrk: the load generator of the benchmark.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        build-essential cmake curl git ca-certificates wrk \
    && rm -rf /var/lib/apt/lists/*

RUN curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs \
        | sh -s -- -y --profile minimal --default-toolchain "${RUST_VERSION}" --no-modify-path \
    && rustc --version \
    && cargo --version

RUN pip install "uv>=0.5" "maturin>=1.9.6,<2"

COPY requirements-test.txt /opt/requirements-test.txt

RUN uv venv --python /usr/local/bin/python3 /opt/venvs/released \
    && uv pip install --python /opt/venvs/released/bin/python \
        -r /opt/requirements-test.txt "django-bolt==${BOLT_RELEASED_VERSION}" \
    && uv venv --python /usr/local/bin/python3 /opt/venvs/minimum \
    && uv pip install --python /opt/venvs/minimum/bin/python \
        -r /opt/requirements-test.txt "django-bolt==${BOLT_MINIMUM_VERSION}"

# For `make lint`.
RUN rustup component add rustfmt clippy

# The servers that the benchmark runs plain Django on.
COPY requirements-bench.txt /opt/requirements-bench.txt
RUN uv pip install --python /opt/venvs/released/bin/python -r /opt/requirements-bench.txt \
    && uv pip install --python /opt/venvs/minimum/bin/python -r /opt/requirements-bench.txt

# oha: a load generator that holds a fixed request rate, for the latency at a
# steady load (`make bench-latency`). wrk sends requests as fast as it can.
RUN cargo install oha --version 1.17.0 --locked \
    && rm -rf "${CARGO_HOME}/registry" "${CARGO_HOME}/git"

WORKDIR /app
