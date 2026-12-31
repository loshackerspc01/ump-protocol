FROM rust:1.100-slim-trixie AS builder
WORKDIR /build
COPY Cargo.toml Cargo.lock ./
COPY src ./src
COPY examples ./examples
RUN --mount=type=cache,target=/usr/local/cargo/registry \
    --mount=type=cache,target=/build/target \
    cargo build --locked --release \
    && install -D target/release/ump-protocol /out/ump-protocol

FROM debian:trixie-slim
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --system --uid 10001 --no-create-home ump
COPY --from=builder /out/ump-protocol /usr/local/bin/ump-protocol
USER 10001:10001
ENV UMP_BIND_ADDRESS=0.0.0.0:8080
EXPOSE 8080
# Con TLS (compose.yaml) el healthcheck de compose usa https y el certificado del servicio.
HEALTHCHECK --interval=60s --timeout=3s --start-period=60s --start-interval=2s --retries=2 CMD curl --fail --silent http://127.0.0.1:8080/health || exit 1
ENTRYPOINT ["/usr/local/bin/ump-protocol"]
