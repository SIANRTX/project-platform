#!/bin/sh
set -eu
: "${LIVEKIT_API_KEY:?LIVEKIT_API_KEY is required}"
: "${LIVEKIT_API_SECRET:?LIVEKIT_API_SECRET is required}"
sed "s|__LIVEKIT_API_KEY__|${LIVEKIT_API_KEY}|g; s|__LIVEKIT_API_SECRET__|${LIVEKIT_API_SECRET}|g" /etc/livekit/livekit.yaml.template > /tmp/livekit.yaml
exec /livekit-server --config /tmp/livekit.yaml
