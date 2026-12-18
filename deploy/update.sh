#!/usr/bin/env bash
# Deploys origin/main on the Pi when it has moved; run every few minutes by
# tsumegolab-deploy.timer. --force rebuilds and restarts even without new commits.
# The repo is public, so the Pi pulls instead of hosting a GitHub Actions runner
# that pull requests from forks could reach.
set -euo pipefail

main() {
  cd "$(dirname "$0")/.."
  # the timer and `make deploy` may overlap: only one deploy at a time
  exec 9>"/tmp/tsumegolab-deploy.lock"
  flock -n 9 || { echo "Another deploy is running"; return 0; }
  git fetch --quiet origin main
  local running
  running="$(docker compose -f compose.prod.yaml ps --status running -q web)"
  if [[ "${1:-}" != "--force" && -n "$running" && "$(git rev-parse HEAD)" == "$(git rev-parse origin/main)" ]]; then
    return 0
  fi
  git reset --quiet --hard origin/main
  echo "Deploying $(git log -1 --format='%h %s')"
  docker compose -f compose.prod.yaml up -d --build --wait --remove-orphans
  docker image prune -f >/dev/null
}

# the whole file is parsed before main runs, so the reset may rewrite this script safely
main "$@"
