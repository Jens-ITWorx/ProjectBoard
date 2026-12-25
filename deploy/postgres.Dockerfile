FROM postgres:17-alpine3.24@sha256:f9cf3e1f0066f0eb0c48707d864f0ac5941e9ff454a072077d97a4d278d07d73

# The entrypoint runs directly as postgres against the image-owned data directory.
# Security updates on top of the pinned base image. No exact versions: Alpine removes a version once a newer one
# is out, which would break the build. Build with --pull --no-cache for a release; the image scan checks the result.
RUN apk upgrade --no-cache && rm /usr/local/bin/gosu
USER postgres
