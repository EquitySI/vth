#!/bin/sh
# Prepares the mounted home (VT_HOME, default /vth) and starts the server.
# The folder is the host's ~/.vth: config, data (parquet), alphas, profiles and chat settings live in it,
# so a rebuilt image keeps them. The sample alphas of the image are copied once, into an empty alphas folder.
set -eu

home="${VT_HOME:-/vth}"
mkdir -p "$home/alphas" "$home/data" "$home/profiles" "$home/chat"

seed="${VT_SEED_ALPHAS:-/app/seed-alphas}"
if [ -d "$seed" ] && [ -z "$(ls -A "$home/alphas" 2>/dev/null)" ]; then
    cp -R "$seed"/. "$home/alphas"/
fi

# The market profiles that come with the image: into a home that was never used, never over a file of it.
python -m vector_trading.services.plugin_bundle || echo "plugins: the bundled profiles were not copied" >&2

# The example (docs/docker.md): `vth examples generate`, run once when the container starts the server.
# VT_EXAMPLES=0 turns it off, and a failed step is logged to $home/examples.log: it never stops the server.
if [ "${1:-}" = "vth" ] && [ "${2:-}" = "serve" ]; then
    vth-seed-examples || echo "examples: failed, see $home/examples.log" >&2
fi

exec "$@"
