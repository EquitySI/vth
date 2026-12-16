#!/bin/sh
# Which compose files `make docker-up` uses, and how to open the site afterwards.
#
#   docker_files.sh files    prints "-p vector-trading -f compose.yaml [-f compose.traefik.yaml] [-f compose.override.yaml]"
#   docker_files.sh access   prints the URLs of the site and, behind Traefik, the line that maps its name
#
# The Traefik file is used when the external Docker network `traefik-network` exists, and
# compose.override.yaml when it exists in the current folder, last (compose reads it by itself only without
# -f). VT_COMPOSE_FILES (space separated file names) replaces that choice, the override file included. The project name is fixed (COMPOSE_PROJECT_NAME
# overrides it): compose would otherwise name it after the folder, and a second checkout of the repository
# would then try to create a second container called `vth`. Needs only POSIX sh and, for the network, `docker`.
set -eu

network="${VT_TRAEFIK_NETWORK:-traefik-network}"
project="${COMPOSE_PROJECT_NAME:-vector-trading}"

files() {
    if [ -n "${VT_COMPOSE_FILES:-}" ]; then
        printf -- '-p %s ' "$project"
        for f in $VT_COMPOSE_FILES; do printf -- '-f %s ' "$f"; done
        printf '\n'
        return
    fi
    out="-p $project -f compose.yaml"
    if docker network inspect "$network" >/dev/null 2>&1; then
        out="$out -f compose.traefik.yaml"
    fi
    if [ -f compose.override.yaml ]; then
        out="$out -f compose.override.yaml"
    fi
    printf '%s\n' "$out"
}

address() {
    ip="$(hostname -I 2>/dev/null | awk '{print $1}')" || ip=""
    if [ -z "$ip" ]; then ip="$(ipconfig getifaddr en0 2>/dev/null)" || ip=""; fi
    printf '%s\n' "${ip:-<address of this computer>}"
}

access() {
    port="${VT_PORT:-8976}"
    echo "Site:     http://localhost:$port"
    case "$(files)" in
    *compose.traefik.yaml*)
        host="${VT_TRAEFIK_HOST:-vector-trading.equitysi.local}"
        echo "Traefik:  http://$host"
        echo "A .local name has no DNS: on the computer of the browser add a line to /etc/hosts"
        printf '%s\n' 'On Windows the file is C:\Windows\System32\drivers\etc\hosts'
        echo "The line:"
        echo "  $(address) $host"
        ;;
    esac
}

case "${1:-}" in
files) files ;;
access) access ;;
*)
    echo "usage: docker_files.sh files|access" >&2
    exit 2
    ;;
esac
