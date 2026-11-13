#!/usr/bin/env bash
# Deploy one commit of main to this server. Run by GitHub Actions, and by nothing else.
#
# GitHub's deploy key is pinned to this script in root's authorized_keys:
#
#   restrict,command="/root/LuminaVideo/infra/deploy/deploy.sh" ssh-ed25519 AAAA... github-deploy
#
# so whoever holds that key can do exactly one thing — deploy a commit that is already on
# main — and cannot open a shell, forward a port or run anything else. The commit to deploy
# arrives as the SSH command line, which `command=` puts in SSH_ORIGINAL_COMMAND.
#
# By hand, on the server:  ~/LuminaVideo/infra/deploy/deploy.sh <full commit sha>
set -euo pipefail

sha="${SSH_ORIGINAL_COMMAND:-${1:-}}"
if [[ ! "$sha" =~ ^[0-9a-f]{40}$ ]]; then
  echo "deploy: expected a full commit sha, got '${sha}'" >&2
  exit 2
fi

repo=/root/LuminaVideo
cd "$repo"

# Only ever forward along main, and only to a commit that is on it: a sha from a branch or a
# fork is refused rather than checked out.
git fetch --quiet origin main
if ! git merge-base --is-ancestor "$sha" origin/main; then
  echo "deploy: $sha is not on main" >&2
  exit 3
fi
if git merge-base --is-ancestor "$sha" HEAD && [[ "$(git rev-parse HEAD)" != "$sha" ]]; then
  # An older run finishing after a newer one already deployed: going back would undo it.
  echo "deploy: $sha is older than what is running ($(git rev-parse --short HEAD)); skipping"
  exit 0
fi
git merge --quiet --ff-only "$sha"
echo "deploy: at $(git log --oneline -1)"

dc() {
  docker compose -f infra/docker/compose.prod.yml --env-file .env.production "$@"
}

# `migrate` runs to completion before the API and workers start (compose's depends_on), and
# workers hand their running jobs back on the way down, so a deploy pauses work for seconds
# rather than losing it.
dc up -d --build --remove-orphans migrate api light render retention recorder backup
# The recorder and the backup run mounted files: restart them so they run this commit's code.
dc restart recorder backup >/dev/null
# Caddy reads a Caddyfile mounted as a single file, which keeps pointing at the old file once
# git replaces it; when the two differ, start Caddy again on the new one.
if ! dc exec -T caddy cat /etc/caddy/Caddyfile | cmp -s - infra/docker/Caddyfile; then
  echo "deploy: the Caddyfile changed; restarting Caddy"
  dc up -d --force-recreate caddy
fi
docker image prune -f >/dev/null
#: Every build leaves layers behind; by Nov 2026 they had grown to 54 GB. A week's are kept.
docker builder prune -f --filter until=168h >/dev/null

for _ in $(seq 1 30); do
  #: Asked from inside the container: the API is only exposed to Caddy, not on the host.
  if dc exec -T api python -c \
    "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)" \
    >/dev/null 2>&1; then
    echo "deploy: api healthy"
    dc ps --format '{{.Service}} {{.Status}}'
    exit 0
  fi
  sleep 2
done
echo "deploy: the API did not come back healthy" >&2
dc logs --tail 40 api >&2
exit 4
