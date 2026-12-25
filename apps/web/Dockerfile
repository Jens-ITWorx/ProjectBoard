FROM node:22-alpine@sha256:1314fb30ec37592d5845e5a160d522c0e680972aa534549940b8d73bde88481a AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN --mount=type=cache,id=projectboard-npm22,target=/root/.npm npm ci --prefer-offline
COPY . .
ARG VITE_OIDC_ISSUER
ARG VITE_OIDC_CLIENT_ID
ENV VITE_OIDC_ISSUER=$VITE_OIDC_ISSUER
ENV VITE_OIDC_CLIENT_ID=$VITE_OIDC_CLIENT_ID
ARG VITE_TIME_ZONE=Europe/Brussels
ENV VITE_TIME_ZONE=$VITE_TIME_ZONE
RUN npm run build && node scripts/precompress.mjs && node scripts/security-headers.mjs > security-headers.conf
FROM nginxinc/nginx-unprivileged:alpine@sha256:b5047b9b76845eac124358373c6852377c52e4b05834a47647e955dd91cb8f1e
USER root
# Security updates on top of the pinned base image. No exact versions: Alpine removes a version once a newer one
# is out, which would break the build. Build with --pull --no-cache for a release; the image scan checks the result.
RUN apk upgrade --no-cache
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/security-headers.conf /etc/nginx/security-headers.conf
COPY --from=build /app/dist /usr/share/nginx/html
USER 101:101
EXPOSE 8080
