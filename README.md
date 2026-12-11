# SproutShield 🌱🛡️

[![Android CI](https://github.com/sproutshield/sproutshield/actions/workflows/android.yml/badge.svg)](https://github.com/sproutshield/sproutshield/actions/workflows/android.yml)
[![Windows CI](https://github.com/sproutshield/sproutshield/actions/workflows/windows.yml/badge.svg)](https://github.com/sproutshield/sproutshield/actions/workflows/windows.yml)
[![Web / Server CI](https://github.com/sproutshield/sproutshield/actions/workflows/web.yml/badge.svg)](https://github.com/sproutshield/sproutshield/actions/workflows/web.yml)
[![Website](https://img.shields.io/badge/Website-sproutshield.org-10b981)](https://sproutshield.org)

> **Stay safe online. Together.**

SproutShield is a **free, source-available family safety, parental control, and scam protection platform** for Android and Windows. It helps protect **children, teens, elderly relatives, and anyone who wants a privacy-first safety net online** — with app/web blocking, screen-time insights, Scam Shield warnings, location awareness, and on-device risk detection — without spying on private messages.

This project started as a self-hostable, auditable alternative to apps like [Bark](https://www.bark.us), and has grown to also protect elderly family members and adults from online scams (gift-card urgency, "Hi mum" impersonation, fake tax/safe-account threats, and remote-access traps like AnyDesk/TeamViewer). Rules and ML models run **on the device** first, with optional ephemeral server-side LLM triage that analyses suspicious text in memory only and **never stores or displays raw messages**.

**Core belief:** Online safety and scam protection should be free. Every family deserves protection online, regardless of income.

---

## 🚀 What we're building

- **Android app** — native Kotlin + Jetpack Compose with on-device ONNX risk detection, Scam Shield warnings, app/website blocking, "My Activity" screen-time view, and Parent/Carer PIN lock.
- **Windows agent** — C# / .NET 8 Windows Service + WPF tray app with UI Automation text analysis, Scam Shield warnings, app/hosts blocking, "My Activity" category charts, Parent PIN lock, and a self-healing watchdog.
- **Family dashboard** — Next.js web app supporting Child, Teen, and Elder/Adult profiles, per-device policies, usage charts, location map, and redacted safety alerts.
- **Self-hosted server + optional ephemeral AI** — FastAPI backend with Docker Compose profiles for local Ollama or LiteLLM triage (zero persistence of raw content).

## 🐳 Quick start

```bash
git clone https://github.com/sproutshield/sproutshield.git
cd sproutshield
./scripts/setup.sh minimal
```

Then open http://localhost:3000 for the dashboard.

Other profiles:
- `./scripts/setup.sh full` — includes local Ollama LLM
- `./scripts/setup.sh litellm` — uses LiteLLM proxy for external providers

See [docs/SETUP.md](./docs/SETUP.md) for details.

## 📱 Test on a real Android device

See [docs/REAL_DEVICE_TEST.md](./docs/REAL_DEVICE_TEST.md) for a step-by-step guide to register, pair, block apps, and view alerts end-to-end.

## 📦 Download prebuilt apps

Every successful build on `main` is published as a rolling **latest** release:

- **Android release APK** (`sproutshield-android.apk`) — install directly on a phone/tablet (plus `sproutshield-android.aab` for Google Play).
- **Windows agent** — run on a child's Windows PC.
  - *Note:* The Windows installer is currently unsigned, so Windows SmartScreen may show *"Windows protected your PC"* — choose **More info → Run anyway**. You can verify any download against `SHA256SUMS.txt` or with `gh attestation verify <file> -R sproutshield/sproutshield` (see [CODE_SIGNING.md](./CODE_SIGNING.md)).

Get them from the [Releases](https://github.com/sproutshield/sproutshield/releases) page. Tagged releases (`v*.*.*`) are marked stable; `latest` is a prerelease snapshot.

## 🌐 Hosting options

SproutShield is designed to be easy to self-host, but not every parent has a home server.

- **Self-host at home** — Docker Compose on a PC, NAS, or Raspberry Pi.
- **Self-host + Cloudflare Tunnel** — expose your home server securely without opening router ports or needing a static IP.
- **Free cloud** — Oracle Cloud Always Free tier.
- **Cheap cloud** — Fly.io or a Hetzner VPS from ~£4/month.
- **Future managed service** — a donation/pay-what-you-can hosted option for non-technical parents.

See [docs/HOSTING_OPTIONS.md](./docs/HOSTING_OPTIONS.md) for a full comparison and [docs/SETUP_CLOUDFLARE_TUNNEL.md](./docs/SETUP_CLOUDFLARE_TUNNEL.md) for a copy-paste remote-access guide.

## 📄 Documentation

- [Product specification](./SPEC.md)
- [Setup guide](./docs/SETUP.md)
- [Architecture](./docs/ARCHITECTURE.md)
- [LLM integration](./docs/LLM_INTEGRATION.md)
- [On-device ML](./docs/ON_DEVICE_ML.md)
- [Hosting options](./docs/HOSTING_OPTIONS.md)
- [Oracle Cloud deployment](./docs/SETUP_ORACLE_CLOUD.md)
- [Cloudflare Tunnel setup](./docs/SETUP_CLOUDFLARE_TUNNEL.md)
- [Privacy policy](./PRIVACY.md)
- [Code signing policy](./CODE_SIGNING.md)

## 🛠️ Tech stack

| Layer | Technology |
|---|---|
| Android app | Kotlin, Jetpack Compose, Room, AccessibilityService, UsageStatsManager |
| Windows agent | C# / .NET 8 Windows Service, WPF Tray App, UI Automation |
| Family dashboard | Next.js 15, React, TypeScript, AG Grid |
| Backend | FastAPI, SQLAlchemy, SQLite |
| On-device ML | ONNX Runtime (Lighthouse Keeper + MiniLMv2 toxicity + Scam Shield patterns) |
| Ephemeral AI triage | Optional Ollama (local Docker) or LiteLLM gateway |
| CI/CD | GitHub Actions |

## 🤝 Contributing

We'd love your help. See [CONTRIBUTING.md](./CONTRIBUTING.md) for how to get started.

Good first issues will be tagged `good first issue`.

## 📝 License

[Elastic License 2.0 (ELv2)](./LICENSE) — source-available, free to use, modify, and self-host. Providing SproutShield to third parties as a hosted or managed service is not permitted without a separate commercial agreement.

---

*Built with care.*
