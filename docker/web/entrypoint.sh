#!/bin/sh
# Starts Caddy with its request body limit derived from the API's upload limit, so for any
# upload the API's own 413 answers first (5 MiB margin for the multipart wrapping).
set -eu

: "${AITY_SITE_ADDRESS:?set AITY_SITE_ADDRESS (e.g. aity.tungo-dev.com or http://localhost)}"
mb="${AITY_MAX_UPLOAD_MB:-20}"
case "$mb" in
  '' | *[!0-9]*) echo "AITY_MAX_UPLOAD_MB must be a whole number of MB, got '$mb'" >&2; exit 1 ;;
esac
export AITY_REQUEST_BODY_MAX="$((mb + 5))MiB"

exec caddy run --config /etc/caddy/Caddyfile --adapter caddyfile
