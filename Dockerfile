# One image: the Rust extension, the Python services, the API server and the built UI (Spec 26).
FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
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

FROM python:3.12-slim
COPY --from=build /dist/*.whl /tmp/
RUN pip install /tmp/*.whl && rm /tmp/*.whl
WORKDIR /app
COPY alphas ./alphas
COPY --from=web /web/dist ./web/dist
ENV VT_HOME=/app WEB_DIST=/app/web/dist
EXPOSE 8000
CMD ["pbt", "serve", "--host", "0.0.0.0", "--port", "8000", "--allow-remote"]
