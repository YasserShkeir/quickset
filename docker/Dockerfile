# syntax=docker/dockerfile:1.7
#
# Development and test image for quickset.
#
# One image holds the whole test matrix, as two Python environments:
#
#   /opt/venvs/released   django-bolt from PyPI. It has no native routes, so
#                         only the Python tiers can run here.
#   /opt/venvs/master     django-bolt built from a pinned commit of master.
#                         It has native routes, so every tier can run here.
#
# The Rust toolchain stays in the image because the native executor of
# quickset is compiled inside the container (see scripts/in-container).

FROM python:3.13-slim

# Keep these three in step with docs/TESTING.md.
ARG RUST_VERSION=1.99.1
ARG BOLT_RELEASED_VERSION=0.13.0
ARG BOLT_MASTER_REF=f42ed9e45250bf4de31aa117683aed0558c3991e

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
    BOLT_MASTER_REF=${BOLT_MASTER_REF} \
    PATH=/opt/cargo/bin:${PATH}

# build-essential and cmake: django-bolt compiles C code (aws-lc, zstd, mimalloc).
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
        -r /opt/requirements-test.txt "django-bolt==${BOLT_RELEASED_VERSION}"

# Build django-bolt from the pinned commit. The clone, the Cargo target folder
# and the registry are removed in the same layer, so the layer keeps only the
# installed wheel.
RUN uv venv --python /usr/local/bin/python3 /opt/venvs/master \
    && uv pip install --python /opt/venvs/master/bin/python -r /opt/requirements-test.txt \
    && mkdir /tmp/bolt && cd /tmp/bolt \
    && git init -q \
    && git remote add origin https://github.com/dj-bolt/django-bolt.git \
    && git fetch -q --depth 1 origin "${BOLT_MASTER_REF}" \
    && git checkout -q FETCH_HEAD \
    && CARGO_BUILD_JOBS=6 maturin build --release \
        --interpreter /opt/venvs/master/bin/python --out /tmp/wheels \
    && uv pip install --python /opt/venvs/master/bin/python /tmp/wheels/*.whl \
    && cd / \
    && rm -rf /tmp/bolt /tmp/wheels "${CARGO_HOME}/registry" "${CARGO_HOME}/git"

# For `make lint`. They are added last, so that a change here does not build
# django-bolt again.
RUN rustup component add rustfmt clippy

# The servers that the benchmark runs plain Django on. Also added after
# django-bolt, for the same reason.
COPY requirements-bench.txt /opt/requirements-bench.txt
RUN uv pip install --python /opt/venvs/released/bin/python -r /opt/requirements-bench.txt \
    && uv pip install --python /opt/venvs/master/bin/python -r /opt/requirements-bench.txt

# oha: a load generator that holds a fixed request rate, for the latency at a
# steady load (`make bench-latency`). wrk sends requests as fast as it can.
RUN cargo install oha --version 1.17.0 --locked \
    && rm -rf "${CARGO_HOME}/registry" "${CARGO_HOME}/git"

WORKDIR /app
