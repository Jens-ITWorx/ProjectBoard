FROM node:22-alpine@sha256:1314fb30ec37592d5845e5a160d522c0e680972aa534549940b8d73bde88481a AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
ARG VITE_OIDC_ISSUER
ARG VITE_OIDC_CLIENT_ID
ENV VITE_OIDC_ISSUER=$VITE_OIDC_ISSUER
ENV VITE_OIDC_CLIENT_ID=$VITE_OIDC_CLIENT_ID
RUN npm run build
FROM nginxinc/nginx-unprivileged:alpine@sha256:b5047b9b76845eac124358373c6852377c52e4b05834a47647e955dd91cb8f1e
USER root
RUN apk add --no-cache brotli-libs=1.2.1-r0 busybox=1.37.0-r32 busybox-binsh=1.37.0-r32 \
    curl=8.23.0-r0 libcurl=8.23.0-r0 libcrypto3=3.5.10-r0 libssl3=3.5.10-r0 \
    libexpat=2.11.0-r0 libxml2=2.13.9-r5 libxslt=1.1.43-r4 musl=1.2.6-r3 \
    musl-utils=1.2.6-r3 ssl_client=1.37.0-r32 zlib=1.4-r0
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
USER 101:101
EXPOSE 8080
