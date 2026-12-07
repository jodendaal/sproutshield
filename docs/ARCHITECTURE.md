# SproutShield Architecture

This document describes how the SproutShield pieces fit together.

## High-level flow

```
┌─────────────────┐      HTTPS/WSS      ┌─────────────────────┐
│  Parent Phone   │ ◄──────────────────► │   SproutShield      │
│  or Web Browser │                     │   Server (FastAPI)  │
└─────────────────┘                     └──────────┬──────────┘
                                                   │
                       pairing / policy / alerts   │
                                                   ▼
                                            ┌──────────────┐
                                            │ Child Device │
                                            │  (Android)   │
                                            └──────────────┘
                                                   │
                      optional local/external      │
                      LLM analysis                 ▼
                                            ┌──────────────┐
                                            │ Ollama /     │
                                            │ LiteLLM      │
                                            └──────────────┘
```

## Child Android app

The child app is the enforcement layer. It runs as a foreground service and uses:

- **`UsageStatsManager`** — track app usage and enforce time limits.
- **`AccessibilityService`** — detect foreground apps for app blocking and read browser URLs for web filtering.
- **`VpnService`** — local DNS-filtering VPN to block domains without routing traffic to a remote server.
- **`DeviceAdminReceiver`** — tamper resistance / uninstall protection.
- **`FusedLocationProvider`** / **`GeofencingClient`** — location and geofence alerts.
- **`NotificationListenerService`** — optional, for risk scanning on notifications.
- **Room database** — cache policies and usage data locally.
- **TensorFlow Lite / ML Kit** — on-device risk classification.

## Backend server (FastAPI)

Responsibilities:

- Parent account creation and JWT auth
- Family and device management
- Policy storage and sync
- Alert ingestion from child devices
- Optional LLM analysis of alerts
- WebSocket/SSE for live updates

It uses SQLite by default so a single Docker container is enough for most families. Database schema migrations are managed with **Alembic** (`services/server/alembic/`) and support both SQLite (default `DATABASE_URL=sqlite:////data/sproutshield.db`) and PostgreSQL (`DATABASE_URL=postgresql+psycopg://...`).

## Parent dashboard (Next.js)

A web app that works on desktop and mobile browsers. It talks to the FastAPI backend and provides:

- Family setup and pairing
- Rule editing
- Live controls (pause internet, lock device, locate)
- Alert inbox
- Usage reports

## LLM stack (optional)

### Local mode (`docker-compose.full.yml`)
Ollama runs inside Docker. The backend sends short anonymized snippets to `ollama/llama3.2`. No internet required, no API costs.

### External mode (`docker-compose.litellm.yml`)
LiteLLM acts as a unified gateway. One environment variable switches between OpenAI, Anthropic, Groq, or another Ollama host.

### LLM off mode (`docker-compose.yml`)
No LLM container. Risk detection uses on-device TensorFlow Lite / ML Kit only.

## Data flow principles

1. **Enforce locally** — rules are cached on the child device and work offline.
2. **Upload the minimum** — only category, confidence, and a short snippet leave the device.
3. **LLM is optional** — the app is fully functional without it.
4. **Parent owns the data** — SQLite DB is in a Docker volume on their machine.

## Security notes

- All backend communication uses TLS in production; local dev uses plain HTTP.
- Pairing uses short-lived codes.
- JWT tokens are scoped to family/device.
- LLM snippets are anonymized and not logged by LiteLLM by default.

## Scaling ideas (future)

- Replace SQLite with PostgreSQL for multi-family managed hosting.
- Add Redis for WebSocket broadcasting.
- Split ML inference into a dedicated worker service.
