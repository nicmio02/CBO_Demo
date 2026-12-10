#!/bin/sh
# 99-autoreload.sh: mounted into /docker-entrypoint.d/ so nginx picks up
# certificates renewed by the certbot container.
while :; do
    # Optional: Instead of sleep, detect config changes and only reload if necessary.
    sleep 6h
    nginx -t && nginx -s reload
done &
