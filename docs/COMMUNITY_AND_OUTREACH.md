# Community & Outreach Plan

SproutShield is a free, source-available project. We want contributors, testers, and like-minded projects to know about it. This document tracks where to find them and how to approach them.

## Projects we can learn from / collaborate with

These are active open-source projects in the same space. They are not competitors — they prove demand and many share our values.

| Project | Repo | Stack | Why reach out | Contact / Maintainer |
|---|---|---|---|---|
| **Child Screen Time** | [childscreentime/cst](https://github.com/childscreentime/cst) | Android (screen time, blocking) | Mature screen-time enforcement; could share blocklist/overlay code | @vyaslav |
| **Acutis Firewall** | [phasnox/acutis_firewall_android](https://github.com/phasnox/acutis_firewall_android) | Kotlin + Compose, local VPN DNS filter | Excellent on-device DNS filtering and uninstall protection | @phasnox |
| **OpenWarden** | [modernn/OpenWarden](https://github.com/modernn/OpenWarden) | DPC/Device Owner, local-only | Strong anti-bypass ethics and ADRs; similar privacy stance | @modernn |
| **OpenParental** | [Suhaib3100/openparental](https://github.com/Suhaib3100/openparental) | Kotlin child, Flutter parent, NestJS backend | Consent-first, bypass-evident design; backend experience | @Suhaib3100 |
| **KidSafe** | [xMansour/KidSafe](https://github.com/xMansour/KidSafe) | Android parental control | Long-running MIT project with location/geo-fence/SMS features | @xMansour |
| **DetoxWall** | [IsmailAbdulkareem/Detoxwall](https://github.com/IsmailAbdulkareem/Detoxwall) | Kotlin + Compose offline app blocker | Great offline-first approach and Compose UI patterns | @IsmailAbdulkareem |
| **kidctl** | [kidctl/kidctl](https://github.com/kidctl/kidctl) | Rust server, GitOps rules | Interesting GitOps/rules-as-code approach | (see repo) |
| **Kids Device MDM** | [siesta5787/kid-phone-server](https://github.com/siesta5787/kid-phone-server) | Self-hosted MDM server | Device Owner / MDM server experience | (see repo) |
| **SelfLock** | [EtashTyagi/SelfLock](https://github.com/EtashTyagi/SelfLock) | Android app/website blocker | Digital-wellbeing focus; could share block-screen code | @EtashTyagi |
| **Time's Up** | [JordyHers-org/Times-up-flutter](https://github.com/JordyHers-org/Times-up-flutter) | Flutter + Firebase | Cross-platform parent app experience | (see repo) |

## Where to announce / recruit

- **GitHub Explore / Topics**
  - https://github.com/topics/parental-controls-android
  - https://github.com/topics/parental-control
  - https://github.com/topics/children-safety
- **Reddit**
  - r/parenting
  - r/selfhosted
  - r/opensource
  - r/Android
  - r/privacy
- **Hacker News** — "Show HN" post once the child app has a working APK
- **IndieHackers / Product Hunt** — later, when we have a release
- **F-Droid forum** — if we pursue an F-Droid build
- **Local communities** — Basingstoke tech meetups, UK parenting groups

## Suggested outreach message (for GitHub issues / discussions)

> Hi! I'm building SproutShield — a free, source-available parental control app for Android (https://github.com/sproutshield/sproutshield). We're taking a privacy-first, self-hosted approach with Docker and optional local LLMs. I really admire the work you've done on [project name], especially [specific feature]. Would you be open to a quick chat about lessons learned or potential collaboration? No pressure — happy to just say thanks for the great work either way.

## Good first issues to create

Once the skeleton is in place, label these `good first issue`:

1. Add a Docker healthcheck for the Ollama service.
2. Improve README setup instructions for Windows users.
3. Create a sample `docker-compose.override.yml` for common provider keys.
4. Design the login screen for the parent dashboard.
5. Write unit tests for the FastAPI health endpoint.
6. Add a blocklist category for social media sites.
7. Document AccessibilityService disclosure requirements.

## Maintainer notes

- Be responsive to issues and PRs, even if the answer is "not yet."
- Thank contributors publicly in release notes.
- Keep the codebase welcoming: clear naming, commented architecture decisions, no gatekeeping.
