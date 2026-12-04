#!/usr/bin/env bash
# Sync package/app versions from the root VERSION file.
# Usage: ./scripts/sync-version.sh [--tag]

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

VERSION_FILE="$REPO_ROOT/VERSION"
if [ ! -f "$VERSION_FILE" ]; then
    echo "VERSION file not found at $VERSION_FILE"
    exit 1
fi

VERSION=$(cat "$VERSION_FILE" | tr -d '[:space:]')
if [ -z "$VERSION" ]; then
    echo "VERSION file is empty"
    exit 1
fi

echo "Syncing version $VERSION..."

# Windows binaries read VERSION at build time via apps/child-windows/Directory.Build.props.
# Windows installer
ISS_FILE="$REPO_ROOT/apps/child-windows/src/SproutShield.ChildWindows.Installer/sproutshield-child-windows.iss"
if [ -f "$ISS_FILE" ]; then
    sed -i "s/#define MyAppVersion \"[^\"]*\"/#define MyAppVersion \"$VERSION\"/" "$ISS_FILE"
    echo "  Updated $ISS_FILE"
fi

# Android versionName is read from VERSION at build time, but keep the override default in sync
ANDROID_BUILD_FILE="$REPO_ROOT/apps/child-android/app/build.gradle.kts"
if [ -f "$ANDROID_BUILD_FILE" ]; then
    # No static override needed; versionName reads VERSION file
    echo "  Android reads version from VERSION file at build time"
fi

# Server Dockerfile default fallback
DOCKERFILE="$REPO_ROOT/services/server/Dockerfile"
if [ -f "$DOCKERFILE" ]; then
    sed -i "s/ARG VERSION=.*/ARG VERSION=$VERSION/" "$DOCKERFILE"
    echo "  Updated $DOCKERFILE default"
fi

# docker-compose.yml default fallback
COMPOSE_FILE="$REPO_ROOT/docker-compose.yml"
if [ -f "$COMPOSE_FILE" ]; then
    sed -i "s/VERSION=\\\${VERSION:-[^}]*}/VERSION=\\\${VERSION:-$VERSION}/" "$COMPOSE_FILE"
    echo "  Updated $COMPOSE_FILE default"
fi

echo "Version sync complete."

if [ "${1:-}" = "--tag" ]; then
    TAG="v$VERSION"
    if git rev-parse "$TAG" >/dev/null 2>&1; then
        echo "Tag $TAG already exists."
    else
        git tag -a "$TAG" -m "Release $TAG"
        git push origin "$TAG"
        echo "Created and pushed tag $TAG"
    fi
fi
