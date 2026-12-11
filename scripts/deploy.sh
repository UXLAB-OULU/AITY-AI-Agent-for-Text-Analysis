#!/usr/bin/env bash
# Update the production stack on the VM. Steps around it: docs/runbook.md, "Update".
set -euo pipefail

usage() {
    cat <<'END'
Usage: bash scripts/deploy.sh

Pulls the current branch, builds, migrates, restarts and waits for the ready check.

Environment:
  AITY_DATA_DIR      data folder that must be a mount point (/media/volume)
  AITY_READY_URL     ready check (https://aity.tungo-dev.com/api/v1/health/ready)
  AITY_READY_TIMEOUT seconds to wait for it (180)

Exit codes: 0 ready, 1 not ready in time, 2 volume not mounted or bad argument,
anything else: the status of the command that failed.
END
}

# all in one function: bash reads it whole before `git pull` can rewrite this file
main() {
    case "${1:-}" in
        "") ;;
        -h | --help) usage; return 0 ;;
        *) usage >&2; return 2 ;;
    esac
    local data_dir=${AITY_DATA_DIR:-/media/volume}
    local url=${AITY_READY_URL:-https://aity.tungo-dev.com/api/v1/health/ready}
    local timeout=${AITY_READY_TIMEOUT:-180}

    cd "$(dirname "${BASH_SOURCE[0]}")/.."
    if ! mountpoint -q "$data_dir"; then
        echo "deploy: $data_dir is not a mount point; nothing changed" >&2
        return 2
    fi
    git pull --ff-only
    docker compose build
    docker compose run --rm backend alembic upgrade head
    docker compose up -d

    local deadline=$((SECONDS + timeout))
    until [ "$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$url" || true)" = 200 ]; do
        if ((SECONDS >= deadline)); then
            echo "deploy: not ready after ${timeout} s" >&2
            curl -s --max-time 10 "$url" >&2 || true
            echo >&2
            docker compose logs --tail 50 backend >&2 || true
            return 1
        fi
        sleep 5
    done
    echo "deploy: ready at $(git rev-parse --short HEAD)"
}

main "$@"
exit
