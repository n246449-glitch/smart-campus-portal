#!/bin/sh
set -eu

certs=/etc/nginx/local-certs
if [ ! -e "$certs/lab.local.crt" ] && [ ! -e "$certs/lab.local.key" ]; then
    certs=/var/lib/nginx/certs
    if [ ! -s "$certs/lab.local.crt" ] || [ ! -s "$certs/lab.local.key" ]; then
        umask 077
        temp=$(mktemp -d "$certs/.tls.XXXXXX")
        trap 'rm -rf -- "$temp"' EXIT
        openssl req -x509 -newkey rsa:2048 -sha256 -nodes -days 365 \
            -subj '/CN=lab.local' \
            -addext 'subjectAltName=DNS:lab.local,DNS:localhost,IP:127.0.0.1' \
            -keyout "$temp/lab.local.key" -out "$temp/lab.local.crt"
        rm -f "$certs/lab.local.crt" "$certs/lab.local.key"
        mv "$temp/lab.local.key" "$certs/lab.local.key"
        mv "$temp/lab.local.crt" "$certs/lab.local.crt"
    fi
fi

ln -sfn "$certs" /etc/nginx/certs
