# The collector image has no shell or HTTP client, so the health check brings its own static one.
FROM alpine:3.24@sha256:f59abe656b692d901e184be3445e084786602108599d2a51d229c0f5a48c71bf AS probe
RUN apk add --no-cache busybox-static
FROM otel/opentelemetry-collector:0.167.0@sha256:5aa3a4501ec3748a48ec7bc1558ce8803d8250f3f859cd8fbc789f3f771dac83
COPY --from=probe /bin/busybox.static /wget
COPY otel-collector.yaml /etc/otelcol/config.yaml
USER 10001:10001
HEALTHCHECK --interval=30s --timeout=5s --retries=3 --start-period=15s \
    CMD ["/wget", "-q", "-O", "/dev/null", "http://127.0.0.1:13133/"]
