FROM nginx:1.27-alpine

RUN apk add --no-cache openssl
COPY --chmod=755 local-tls.sh /docker-entrypoint.d/15-local-tls.sh
