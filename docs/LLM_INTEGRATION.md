# LLM Integration in SproutShield

SproutShield uses **Lighthouse Keeper** as the primary on-device text-risk classifier. LLM analysis is **entirely optional** and runs server-side only when explicitly enabled.

## What the LLM does (and does not do)

### When `LLM_ENABLED=false` (default)

- The child device runs **Lighthouse Keeper** locally. It detects grooming, sextortion, self-harm, scams, violence, and other risks without sending raw text to the server.
- Alerts are sent to the parent dashboard with the category, severity, and confidence from Lighthouse Keeper.
- No LLM calls are made. No API keys or external providers are needed.
- This is the recommended default for privacy, battery life, and cost.

### When `LLM_ENABLED=true`

- Lighthouse Keeper still runs on the device as the first line of defence.
- Parents can view server LLM status and run a live **"Test LLM connection"** check directly from any device's **Policy** page.
- Parents can opt in per device to **AI-enhanced alert triage** (`ml_settings.llm_analysis_enabled = true`, see [ADR 0003](./adr/0003-ephemeral-llm-alert-triage.md)):
  - Suspicious on-screen text (at or above `llm_pre_threshold`) is escalated to `POST /api/v1/devices/{device_id}/triage`.
  - The server evaluates the text **in memory only** and **never persists raw messages or shows them to parents**.
  - If a genuine risk is confirmed, a redacted, non-verbatim parent-safe summary is saved as an alert. Benign false positives can be suppressed automatically (`llm_suppress_false_positives`).
  - If the LLM is unreachable or in cooldown, the device falls back gracefully to normal on-device alerting (for detections meeting `risk_threshold`).

## Why you might enable an LLM

On-device detection is fast and private but can miss nuance. A lightweight LLM can:

- Better classify context (e.g., distinguishing a joke from genuine grooming).
- Reduce false positives.
- Provide a short explanation for the parent.

## How to enable or disable the LLM

### Disable (default)

```bash
./scripts/setup.sh minimal
```

Or in `docker-compose.override.yml`:

```yaml
services:
  server:
    environment:
      - LLM_ENABLED=false
```

### Enable with a local Ollama model (free, private)

```bash
./scripts/setup.sh full
```

Default model: `ollama/qwen2.5:3b` (~1.9 GB, fast and reliable JSON on CPU; optionally `ollama/gemma3:4b` for extra nuance on hosts with 8–10 GB+ RAM).

### Enable with LiteLLM + external provider

```bash
cp docker-compose.override.yml.example docker-compose.override.yml
# Add your provider key(s)
./scripts/setup.sh litellm
```

Supported models are configured in `services/litellm/config.yaml`.

## What gets sent to the LLM?

Only a **short snippet** plus a system prompt. Example request to `POST /api/v1/llm/analyze`:

```json
{
  "text": "A stranger asked a 13-year-old to send photos and keep it secret."
}
```

Response:

```json
{
  "risk_level": "HIGH",
  "reasoning": "A stranger soliciting photos from a minor...",
  "raw_response": "...",
  "model": "ollama/qwen2.5:3b"
}
```

## API endpoints

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/v1/llm/status` | Check whether server LLM is enabled and which model is configured (parent auth) |
| `POST` | `/api/v1/llm/test` | Run a live synthetic connectivity & latency check against the configured LLM (parent auth) |
| `POST` | `/api/v1/devices/{device_id}/triage` | Ephemeral in-memory LLM triage of escalated on-screen text; never persists raw content (device auth, requires policy opt-in) |
| `POST` | `/api/v1/llm/analyze` | Analyze arbitrary text (parent auth) |
| `POST` | `/api/v1/llm/alerts/{alert_id}/analyze` | Analyze an existing alert (parent auth) |

## Testing locally with an existing LiteLLM proxy

If you already have a LiteLLM proxy running (e.g., `http://192.168.1.224:4000`):

```bash
cd services/server
source .venv/bin/activate
LLM_ENABLED=true \
  LLM_BASE_URL=http://192.168.1.224:4000 \
  LLM_MODEL=Kimi-K2.6 \
  LLM_API_KEY=$LITELLM_MASTER_KEY \
  uvicorn app.main:app --reload
```

Then test:

```bash
curl -X POST http://localhost:8000/api/v1/llm/analyze \
  -H "Authorization: Bearer ***" \
  -H "Content-Type: application/json" \
  -d '{"text":"A stranger asked a 13-year-old to send photos and keep it secret."}'
```

## Cost awareness

- **Ollama**: free after model download.
- **Groq**: very cheap, fast inference.
- **OpenAI/Anthropic**: moderate cost; set rate limits in LiteLLM.

We recommend starting with Ollama or Groq to keep costs low.

## Fallback behaviour

If the LLM is unavailable, rate-limited, or under heavy load:

1. The server caps concurrent LLM calls (`LLM_MAX_CONCURRENCY`, default `2`; set to `1` for CPU-only Ollama), queues excess requests up to `LLM_MAX_QUEUE_SIZE` (default `20`), retries transient `429`/`502`/`503`/`504` errors, and opens a short circuit breaker on repeated failures — returning `429` or `503` with a `Retry-After` header.
2. Child agents (Windows and Android) queue failed `/triage` items locally (deduplicated by fingerprint) instead of immediately creating un-triaged local alerts, and retry `/triage` in the background.
3. If an item still cannot be triaged after the 20-minute safety-valve TTL, the agent falls back to a direct local alert so real threats are never silently dropped during extended outages.
4. In LiteLLM (`services/litellm/config.yaml`), you can also configure `router_settings.fallbacks` to automatically fail over from an external/primary model to a local CPU Ollama model (`ollama/qwen2.5:3b` or `ollama/gemma3:4b`).

## Configuration reference

| Env var | Default | Meaning |
|---|---|---|
| `LLM_ENABLED` | `false` | Enable LLM analysis |
| `LLM_BASE_URL` | `http://localhost:4000` | LiteLLM/Ollama endpoint |
| `LLM_MODEL` | `ollama/qwen2.5:3b` | Model identifier |
| `LLM_API_KEY` | (empty) | API key for LiteLLM proxy |
| `LLM_MAX_CONCURRENCY` | `2` | Max concurrent LLM triage calls (use `1` for CPU-only Ollama) |
| `LLM_MAX_QUEUE_SIZE` | `20` | Max queued triage requests waiting for a slot |
| `LLM_QUEUE_WAIT_TIMEOUT_SECONDS` | `15.0` | Max seconds a request waits in the server queue before `429` |
| `LLM_RETRY_ATTEMPTS` | `2` | Attempts per triage call for transient `429`/`502`/`503`/`504` errors |
| `LLM_CIRCUIT_BREAKER_THRESHOLD` | `3` | Consecutive failures before opening the circuit breaker |
| `LLM_CIRCUIT_BREAKER_COOLDOWN_SECONDS` | `30.0` | Circuit breaker open duration in seconds |
| `LLM_LOG_TRAINING_FEEDBACK` | `false` | Log AI triage verdicts on server to `feedback.jsonl` (`false_positive` / `true_positive` / `wrong_category`) |
| `LLM_TRAINING_FEEDBACK_PATH` | (auto alongside DB) | Custom path for server `feedback.jsonl` (defaults to `/data/feedback.jsonl` in Docker) |
