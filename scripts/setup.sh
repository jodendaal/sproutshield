#!/usr/bin/env bash
set -euo pipefail

# SproutShield one-command development setup
# Usage: ./scripts/setup.sh [minimal|full|litellm]

PROFILE="${1:-minimal}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

cd "${REPO_ROOT}"

echo "🌱 SproutShield setup — profile: ${PROFILE}"

# Create override file if it doesn't exist
if [ ! -f docker-compose.override.yml ]; then
  cp docker-compose.override.yml.example docker-compose.override.yml
  echo "📝 Created docker-compose.override.yml from example. Edit it to set secrets."
fi

# Pull/build images and start core services
case "${PROFILE}" in
  minimal)
    echo "🐳 Starting minimal stack (backend + web dashboard)..."
    docker compose up --build -d
    ;;
  full)
    echo "🐳 Starting full stack (backend + web + Ollama + LiteLLM)..."
    docker compose -f docker-compose.yml -f docker-compose.full.yml up --build -d
    echo "⬇️  Pulling default Ollama model (this may take a few minutes)..."
    docker exec -it sproutshield-ollama ollama pull qwen2.5:3b || true
    ;;
  litellm)
    echo "🐳 Starting LiteLLM stack (backend + web + LiteLLM proxy)..."
    docker compose -f docker-compose.yml -f docker-compose.litellm.yml up --build -d
    echo "🔑 Make sure you set your provider API keys in docker-compose.override.yml"
    ;;
  *)
    echo "Unknown profile: ${PROFILE}"
    echo "Usage: ./scripts/setup.sh [minimal|full|litellm]"
    exit 1
    ;;
esac

echo ""
echo "✅ SproutShield is starting up."
echo "   Web dashboard: http://localhost:3000"
echo "   API docs:      http://localhost:8000/docs"
echo "   LiteLLM UI:    http://localhost:4000 (if enabled)"
echo ""
echo "📚 Next steps:"
echo "   1. Read docs/SETUP.md"
echo "   2. Edit docker-compose.override.yml to set JWT_SECRET and any API keys"
echo "   3. Start building the child Android app in apps/child-android/"
