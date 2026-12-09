# SproutShield Setup Guide

The goal is **one command to a working stack**. All server-side components run in Docker; the child app is built with Android Studio.

## Prerequisites

- [Docker](https://docs.docker.com/get-docker/) + Docker Compose
- (Optional) [Android Studio](https://developer.android.com/studio) for the child app
- (Optional) An NVIDIA GPU for faster local LLMs — see the `ollama` service comments

## Quick start

```bash
git clone https://github.com/sproutshield/sproutshield.git
cd sproutshield
./scripts/setup.sh minimal
```

The `minimal` profile starts the backend and dashboard with **LLM analysis disabled by default**. All on-device risk detection runs through Lighthouse Keeper, so no API keys or external providers are needed.

Then open:
- Dashboard: http://localhost:3000
- API docs: http://localhost:8000/docs

The first time you use the dashboard:
1. Register a parent account.
2. Create a family.
3. Go to **Devices** and generate a pairing code.
4. Enter the code in the child Android app.

See [REAL_DEVICE_TEST.md](./REAL_DEVICE_TEST.md) for a full walkthrough.

## Stack profiles

### `minimal` — backend + web dashboard
No LLM services. On-device ML only. Best for privacy and lowest cost.

```bash
./scripts/setup.sh minimal
```

### `full` — everything including local Ollama LLM
Downloads and runs a local model inside Docker. No API keys needed, no data leaves your machine.

```bash
./scripts/setup.sh full
```

The default model is `qwen2.5:3b` (~1.9 GB, fast and reliable JSON output on CPU; optionally use `gemma3:4b` on hosts with 8–10 GB+ RAM). On first run it will download ~2 GB.

### `litellm` — connect to external providers
Use OpenAI, Anthropic, Groq, or your own Ollama instance via a single LiteLLM proxy.

```bash
cp docker-compose.override.yml.example docker-compose.override.yml
# Edit docker-compose.override.yml and add your provider API keys
./scripts/setup.sh litellm
```

## Configuration

Copy the example override file and edit it:

```bash
cp docker-compose.override.yml.example docker-compose.override.yml
```

Important variables:

|| Variable | Purpose |
|---|---|---|
|| `JWT_SECRET` | Sign parent auth tokens — change in production! |
|| `LLM_ENABLED` | Turn optional LLM analysis on/off (default: `false`) |
|| `OPENAI_API_KEY` | For OpenAI models via LiteLLM (only if LLM enabled) |
|| `ANTHROPIC_API_KEY` | For Anthropic models via LiteLLM (only if LLM enabled) |
|| `GROQ_API_KEY` | For Groq models via LiteLLM (only if LLM enabled) |

## Updating

```bash
git pull
docker compose pull
docker compose up -d --build
```

## Stopping

```bash
docker compose down
```

To remove all data (including SQLite DB and Ollama models):

```bash
docker compose down -v
```

## Troubleshooting

### Port already in use
Edit `docker-compose.override.yml` to map different host ports:

```yaml
services:
  server:
    ports:
      - "8001:8000"
  web:
    ports:
      - "3001:3000"
```

### Ollama is slow on CPU
Either enable the GPU block in `docker-compose.full.yml` or switch to the `litellm` profile and use Groq/OpenAI.

### Child app can’t reach the server
Make sure your phone is on the same network and use the machine’s LAN IP, not `localhost`.

## Next steps

- Download the on-device ML model for the child app:

  ```bash
  ./scripts/fetch-keeper.sh
  ```

- Read [ARCHITECTURE.md](./ARCHITECTURE.md)
- Read [LLM_INTEGRATION.md](./LLM_INTEGRATION.md)
- Read [ON_DEVICE_ML.md](./ON_DEVICE_ML.md)
- Open Android Studio in `apps/child-android/`
