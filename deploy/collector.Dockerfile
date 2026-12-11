FROM otel/opentelemetry-collector:0.166.0@sha256:5dfb40297a8da893e4e9b6b98d3ddbdd9082f73611170d6381e355e08b235334
COPY otel-collector.yaml /etc/otelcol/config.yaml
USER 10001:10001
