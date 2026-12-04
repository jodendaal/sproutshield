# ADR 0003: Opt-In Ephemeral LLM Alert Triage (Text & Future Multimodal)

- **Status:** Accepted (Phase 1 Implemented; Phase 2 Proposed)
- **Date:** 2026-12-04
- **Scope:** `services/server`, `apps/web`, `apps/child-windows`, `apps/child-android`
- **Related docs:** [LLM_INTEGRATION.md](../LLM_INTEGRATION.md), [ARCHITECTURE.md](../ARCHITECTURE.md), [ADR 0001](./0001-windows-on-device-ml-ensemble.md)

## Context

SproutShield's primary detection layer runs on-device using `CompositeTextRiskAnalyzer` (Lighthouse Keeper ONNX, optional MiniLMv2 toxicity specialist, and deterministic `SafetyPatternAnalyzer` rules). By design, raw screen text never leaves the device—alerts only carry `category`, `severity`, a generic `summary` (e.g., `"Scams detected in discord"`), `confidence`, and a SHA-256 fingerprint.

While this protects privacy and works offline, it has two limitations:
1. **False positives and missed nuance:** Small on-device classifiers struggle to distinguish genuine grooming, sextortion, or scams from gaming banter, jokes, news articles, or homework.
2. **Existing server LLM endpoint lacks context:** `POST /api/v1/llm/alerts/{alert_id}/analyze` only receives `alert.summary`, which contains no conversational context for the LLM to evaluate.
3. **Blind spots in text-only capture:** UI Automation (Windows) and AccessibilityService (Android) cannot read images, memes, shared photos, QR codes, or canvas-rendered game chats.

Parents want higher accuracy and clearer, actionable alert descriptions **without** turning SproutShield into surveillance software that stores or displays a child's private messages or screenshots.

## Decision

Introduce **opt-in, per-device ephemeral LLM triage** controlled by device policy (`MlSettings`), rolled out in two phases:

### Core Privacy Guarantee (Zero Persistence)
- Raw text (and in Phase 2, screenshots) sent from a child device to the server for LLM triage is processed **strictly in memory**.
- Raw content is **never** written to SQLite, alert `details`, or application logs.
- The LLM is prompted to return a structured JSON verdict (`should_alert`, `category`, `severity`, `confidence`, and a **non-verbatim, redacted `parent_summary`** that must not quote raw messages, usernames, phone numbers, URLs, or PII).
- Parents only ever see the resulting alert metadata and sanitized summary—never the underlying content.

### Hybrid Escalation Architecture (Phase 1 — Text)
1. **Policy-controlled (`MlSettings`):**
   - `llm_analysis_enabled: bool = False` — explicit opt-in per device (default off).
   - `llm_mode: Literal["escalate", "periodic"] = "escalate"` — default hybrid escalation mode.
   - `llm_pre_threshold: float = 0.5` — lower local confidence threshold to catch borderline risks for LLM second-opinion without alerting directly on low-certainty local hits.
   - `llm_suppress_false_positives: bool = True` — allows the LLM to suppress local alerts it determines are benign.
   - `llm_cooldown_seconds: int = 30` — per-source cooldown to bound latency, battery, and token costs.
   - `llm_include_screenshot: bool = False` — reserved for Phase 2 (separate explicit opt-in).
2. **Server endpoints:**
   - `GET /api/v1/llm/status` (parent auth): reports `{ enabled, model, supports_vision }` so the dashboard can show whether the server has an LLM configured before a parent enables the policy toggle.
   - `POST /api/v1/devices/{device_id}/triage` (device auth): verifies both `settings.llm_enabled` and the device's `policy.ml_settings.llm_analysis_enabled` (defence in depth), runs ephemeral LLM triage, creates an `Alert` + parent notification only when warranted, and returns `{ triaged, alert_created, suppressed, alert_id, severity, category }`.
3. **Client escalation & graceful fallback (Windows & Android):**
   - When `llm_analysis_enabled` is `true`, the local analyzer uses `effectiveMinRisk = min(risk_threshold, llm_pre_threshold)`.
   - On a local `review`/`high` match, the client calls `POST /api/v1/devices/{device_id}/triage` (subject to per-source cooldown) with the rolling text window, source app, optional domain, and local ML metadata.
   - **Fallback:** If triage fails (network error, server LLM disabled, timeout, or cooldown active), the client falls back to the standard local alert **only if** the local result met `risk_threshold` (borderline hits between `llm_pre_threshold` and `risk_threshold` are silently dropped rather than causing false-positive floods).

### Future Multimodal Extension (Phase 2 — Screenshots)
- Extend `POST /api/v1/devices/{device_id}/triage` and `app/services/llm.py` to accept an optional downscaled JPEG (`image_base64`, max ~1024px) via OpenAI-compatible `image_url` multimodal payloads.
- Capture active foreground window on Windows (`TrayScreenTextWorker`) and use `AccessibilityService.takeScreenshot()` on Android 11+ (respecting `FLAG_SECURE`), skipping password managers and lock screens.
- **Safety requirement:** Gate screenshots behind the separate `llm_include_screenshot` toggle with a prominent UI warning advising **local/self-hosted vision models** (e.g., Ollama `qwen2.5vl` / `llama3.2-vision`) to avoid transmitting potentially sensitive imagery of minors to third-party cloud LLM providers.

## Consequences

### Positive
- Dramatically improves detection accuracy and reduces false positives while preserving child privacy (parents never see raw messages).
- No database schema migration required (`Policy.ml_settings` is already a JSON column).
- Offline-first and zero-cost by default (`llm_analysis_enabled = false`), with clean fallback when the LLM is unavailable.

### Negative / Risks
- Enabling LLM triage sends raw screen text over TLS to the family's SproutShield server (and onward to whichever LLM provider is configured in LiteLLM/Ollama). Families must be informed clearly in the UI, and local Ollama remains the recommended privacy-preserving backend.
- Prompt injection via adversarial on-screen text is possible; mitigated by strict system prompting, structured JSON validation, and keeping deterministic local fallback available.
- Server operators must ensure LiteLLM / proxy request logging is disabled so ephemeral payloads are not persisted outside SproutShield.
