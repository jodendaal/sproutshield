#!/usr/bin/env bash
# Deploy the SproutShield parent portal (server + web) to the Proxmox LXC.
# Run from the repo root on a machine with SSH access to the Proxmox host.

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

PROXMOX_HOST="${PROXMOX_HOST:-192.168.1.222}"
PROXMOX_USER="${PROXMOX_USER:-root}"
LXC_ID="${LXC_ID:-141}"
SSH_KEY="${SSH_KEY:-$HOME/.ssh/hermes_proxmox}"
SSH_OPTS="-i $SSH_KEY -o StrictHostKeyChecking=no"

REMOTE_CMD="pct exec $LXC_ID -- bash -c"
DEPLOY_DIR="/opt/sproutshield"

echo "==> Pulling latest main..."
git pull origin main

VERSION=$(cat VERSION 2>/dev/null || git describe --tags --abbrev=0 2>/dev/null || echo "0.1.0")
export VERSION

echo "==> Deploying version $VERSION"

# Detect which parts changed since the last local commit.
SERVER_CHANGED=false
WEB_CHANGED=false
if git diff --name-only HEAD@{1} HEAD | grep -qE '^services/server/'; then
  SERVER_CHANGED=true
fi
if git diff --name-only HEAD@{1} HEAD | grep -qE '^apps/web/'; then
  WEB_CHANGED=true
fi

# If this is the first run or we can't determine, build both.
if [ "$(git rev-list --count HEAD@{1}..HEAD 2>/dev/null || echo 0)" -eq 0 ]; then
  SERVER_CHANGED=true
  WEB_CHANGED=true
fi

if [ "$SERVER_CHANGED" = true ]; then
  echo "==> Running server tests..."
  (
    cd services/server
    .venv/bin/python -m pytest -q
  )
fi

if [ "$WEB_CHANGED" = true ]; then
  echo "==> Running web typecheck..."
  (
    cd apps/web
    rm -f tsconfig.tsbuildinfo
    npm run typecheck
  )
fi

BUILD_SERVICES=""
[ "$SERVER_CHANGED" = true ] && BUILD_SERVICES="$BUILD_SERVICES server"
[ "$WEB_CHANGED" = true ] && BUILD_SERVICES="$BUILD_SERVICES web"

# Default to rebuilding both if nothing specific was detected.
[ -z "$BUILD_SERVICES" ] && BUILD_SERVICES=" server web"

echo "==> Deploying to Proxmox LXC $LXC_ID..."
ssh $SSH_OPTS "$PROXMOX_USER@$PROXMOX_HOST" \
  "$REMOTE_CMD 'cd $DEPLOY_DIR && export VERSION=$VERSION && git pull origin main && docker compose up -d --build$BUILD_SERVICES'"

echo "==> Waiting for services..."
sleep 5

echo "==> Verifying health..."
HEALTH=$(ssh $SSH_OPTS "$PROXMOX_USER@$PROXMOX_HOST" \
  "$REMOTE_CMD 'curl -sf http://localhost:8000/health'")
echo "Server health: $HEALTH"

WEB_STATUS=$(ssh $SSH_OPTS "$PROXMOX_USER@$PROXMOX_HOST" \
  "$REMOTE_CMD 'curl -sf -o /dev/null -w %{http_code} http://localhost:3000/login'")
echo "Web login status: $WEB_STATUS"

if echo "$HEALTH" | grep -q '"status":"ok"' && [ "$WEB_STATUS" = "200" ]; then
  echo "==> Deploy OK"
  exit 0
else
  echo "==> Deploy verification failed" >&2
  exit 1
fi
