# One image: the Rust extension, the Python services, the API server and the built UI (Spec 26).
FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
# The build type-checks the web tests, which import this file from beside web/ (tests/test_dockerfile_web.py).
COPY vector_trading/examples/manifest.json /vector_trading/examples/manifest.json
RUN npm run build

FROM python:3.12-slim AS build
RUN apt-get update && apt-get install -y --no-install-recommends curl build-essential && rm -rf /var/lib/apt/lists/*
RUN curl https://sh.rustup.rs -sSf | sh -s -- -y --profile minimal
ENV PATH=/root/.cargo/bin:$PATH
RUN pip install maturin
WORKDIR /src
COPY Cargo.toml Cargo.lock rust-toolchain.toml pyproject.toml README.md ./
COPY crates ./crates
COPY vector_trading ./vector_trading
RUN maturin build --release -o /dist

# The plugins of scripts/bundled_plugins.json, each at its commit (Spec 37 section 16.6). A commit that the
# plugin catalog does not list stops the build; an empty list reads nothing from the network.
FROM build AS plugins
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*
RUN pip install /dist/*.whl
COPY scripts/bundle_plugins.py scripts/bundled_plugins.json ./scripts/
RUN python scripts/bundle_plugins.py /bundle

FROM python:3.12-slim
COPY --from=build /dist/*.whl /tmp/
RUN pip install /tmp/*.whl && rm /tmp/*.whl
COPY --from=plugins /bundle/ /usr/local/lib/python3.12/site-packages/
WORKDIR /app
# The home of the install is a mounted folder (the host's ~/.vth). The sample alphas are only a seed.
COPY alphas ./seed-alphas
COPY --from=web /web/dist ./web/dist
COPY docker/entrypoint.sh /usr/local/bin/vth-entrypoint
COPY docker/seed_examples.py /usr/local/bin/vth-seed-examples
# files copied from a checkout keep its modes: make them readable for any user the container runs as
RUN mkdir -m 0777 /vth && chmod 0755 /usr/local/bin/vth-entrypoint /usr/local/bin/vth-seed-examples \
    && chmod -R a+rX /app
ENV VT_HOME=/vth VT_HOST=0.0.0.0 VT_PORT=8976 WEB_DIST=/app/web/dist VT_SEED_ALPHAS=/app/seed-alphas
EXPOSE 8976
HEALTHCHECK --interval=30s --timeout=5s --start-period=120s --retries=3 \
    CMD python -c "import os,urllib.request as u; u.urlopen('http://127.0.0.1:%s/healthz' % os.environ.get('VT_PORT','8976'), timeout=4)"
ENTRYPOINT ["vth-entrypoint"]
# The host and port come from VT_HOST and VT_PORT.
CMD ["vth", "serve", "--allow-remote"]
