# ADR 0006: Per-Category Risk Sensitivity & Actionable Parent Guidance Cards

- **Status:** Accepted & Implemented
- **Date:** 2026-12-07
- **Scope:** `services/server`, `apps/web`, `apps/child-windows`, `apps/child-android`
- **Related docs:** [SPEC.md](../../SPEC.md), [ON_DEVICE_ML.md](../ON_DEVICE_ML.md), [THREAT_INTEL_764.md](../THREAT_INTEL_764.md), [ADR 0001](./0001-windows-on-device-ml-ensemble.md), [ADR 0003](./0003-ephemeral-llm-alert-triage.md)

## Context

SproutShield's on-device Lighthouse Keeper classifier outputs calibrated risk scores across 13 distinct safety categories (`self-harm`, `sextortion`, `grooming`, `sexual-content`, `violence`, `graphic-content`, `eating-disorders`, `substance-use`, `hate-speech`, `scams`, `privacy-threats`, `gambling`, `bullying`). Currently:

1. `MlSettings` only exposes a single global `risk_threshold` (`0.0`–`1.0`). Parents cannot mute low-priority categories (such as mild profanity/hate-speech banter) while keeping strict, high-sensitivity alerting on critical harms (such as `self-harm`, `grooming`, or `sextortion`).
2. The Alerts inbox displays severity, confidence, and triage actions, but does not provide parents or carers with calm, category-specific conversation starters or verified crisis/reporting resources.

## Decision

1. **Per-Category Risk Configuration (`MlSettings.category_settings`):**
   - Extend `MlSettings` with an optional `category_settings: dict[str, CategoryRiskSetting]` where each entry holds `{ enabled: bool = True, threshold: float | None = None }`.
   - When `threshold` is `None`, the on-device analyzer falls back to the global `MlSettings.risk_threshold`.
   - Provide role-aware defaults (`child`, `teen`, `elder` — e.g. `elder` prioritizes `scams` and `privacy-threats` with higher sensitivity while disabling youth-specific noise if desired).
   - Expose per-category toggles and sensitivity presets (`High`, `Standard`, `Low`, `Off`) in the dashboard's **Scam & Risk Shield** policy tab.
2. **Actionable Parent Guidance Cards:**
   - Bundle a curated, static, privacy-preserving guidance catalog in `apps/web` keyed by alert category.
   - Inside the Alert detail drawer (`apps/web/app/dashboard/alerts/page.tsx`), render a guidance card with:
     - Calm, non-punitive conversation starters tailored to the category.
     - Immediate safety/de-escalation steps (e.g., preserving evidence without shaming for sextortion, bank-freeze steps for scams).
     - Verified external help & reporting links (988 Suicide & Crisis Lifeline, Crisis Text Line, Childline / CEOP, NCMEC CyberTipline, FBI IC3 / FTC / Action Fraud).

## Consequences

### Positive
- Dramatically reduces alert fatigue without weakening detection on life-safety categories (`self-harm`, `sextortion`, `grooming`).
- Empowers parents and carers to respond constructively without needing to store or read raw private messages.
- Zero additional ML inference cost; filtering happens on the existing per-category scores already produced by Lighthouse Keeper.

### Negative / Risks
- Parents disabling a high-risk category could miss genuine alerts; the UI should display a clear confirmation warning if a parent attempts to disable `self-harm`, `sextortion`, or `grooming`.
- Crisis helpline numbers vary by country; cards should clearly label region-specific numbers and include international/local emergency guidance.
