# SproutShield — Product Specification

> **Status:** Draft v0.1  
> **Product name:** SproutShield  
> **Tagline:** Grow safe. Stay connected.  
> **Repository:** https://github.com/sproutshield/sproutshield

---

## 1. Executive Summary

SproutShield is a **free, source-available parental control platform** for Android. It gives families the core protections they need — screen-time limits, app blocking, web filtering, location awareness, and on-device risk alerts — without the surveillance-heavy approach or mandatory subscription of incumbent apps like Bark.

The project is designed to be:
- **Free forever** for self-hosters. No paywalls for core safety features.
- **Easy to run** — one `docker compose up` gets the backend, dashboard, and optional LLM stack running.
- **Self-hostable** by technical parents (default data stays under their control).
- **Transparent** (source-available, on-device ML where possible).
- **Contributor-friendly** — clear setup docs, modular architecture, and `good first issue` labels.
- **Realistic to build as an MVP** using modern Android APIs and a familiar web stack.

> **Why free?** Every parent should be able to protect their child online, regardless of income. We’ll fund optional managed hosting / support, not safety features.

---

## 2. Market Research & Opportunity

### 2.1 Incumbent landscape

| Product | Pricing | Strengths | Weaknesses / Gap |
|---|---|---|---|
| **Bark** | $5–$14/mo ($49–$99/yr) | Best social-media/message monitoring; 30+ apps; AI alerts | No true per-app limits; basic location; iOS limitations; closed source |
| **Qustodio** | Free limited / $55–$110/yr | Granular web filtering; geofencing; per-app time limits | Weak social-content monitoring; expensive unlimited tier |
| **Google Family Link** | Free | Deep Android integration | Kids >13 can opt out; no content scanning; limited iOS |
| **Net Nanny** | ~$80/yr (5 devices) | Real-time filtering; clean UI | No SMS/social DM monitoring |
| **Norton Family** | ~$50/yr unlimited | School-time presets; unlimited devices | No real risk alerts; US-centric |
| **Aura / Circle** | $10–$32/mo | Bundled antivirus, VPN, identity protection | Overkill for parents who only want controls; privacy concerns |

### 2.2 Key gaps SproutShield can fill
1. **No mandatory cloud:** most competitors require routing child data through their servers. SproutShield keeps policy enforcement and alerting local by default.
2. **Open & auditable:** parents and security researchers can inspect what the app does.
3. **Fair pricing:** self-host free; paid tier only for managed hosting / advanced ML cloud backup.
4. **Modern Android-first architecture:** uses AccessibilityService + local VpnService + UsageStatsManager, no root.
5. **Teen-privacy respecting:** alerts, not full message logs; conversations over surveillance.

### 2.3 Target users
- Primary: parents of children 6–14 with Android phones/tablets.
- Secondary: schools, foster-care groups, digital-wellness advocates.
- Tertiary: developers who want a hackable parental-control baseline.

---

## 3. Product Vision

**Mission:** Give every family an affordable, transparent way to protect children online while teaching healthy digital habits.

**Value proposition:**
> “Bark-level safety alerts, Qustodio-level controls, Google Family Link-level Android integration — but you own the data and the code.”

**Principles:**
1. **Privacy by design** — on-device enforcement; minimal cloud upload.
2. **Transparency** — source-available, clear permission disclosures.
3. **Empowerment, not surveillance** — alert parents to risks, don’t store full chat logs.
4. **Resilience** — hard for a child to uninstall or bypass without parent consent.
5. **Accessibility** — simple enough for non-technical parents to set up in <10 minutes.

---

## 4. MVP Feature Set

### 4.1 Child Android app (`apps/child-android`)

| Feature | Description | Android APIs |
|---|---|---|
| **Screen-time tracking** | Per-app and total daily usage | `UsageStatsManager` |
| **App blocking & schedules** | Block apps entirely or allow only during set hours | `AccessibilityService` + overlay block screen |
| **Daily time limits** | Per-app and category limits | `UsageStatsManager` + `AccessibilityService` |
| **Web filtering** | Block categories (adult, gambling, violence, social, etc.) and custom domains | Local `VpnService` DNS blackhole |
| **Safe search enforcement** | Force safe search on Google, Bing, YouTube | VPN + browser intent rules |
| **Location tracking** | Live GPS and coarse location for parents | `FusedLocationProvider` |
| **Geofence alerts** | Notify parent on arrival/departure from home/school | `GeofencingClient` |
| **Risk alerts (on-device)** | Scan SMS, notifications, and local images for concerning keywords/patterns using on-device ML | `NotificationListenerService`, MediaStore, TensorFlow Lite / ML Kit |
| **Tamper protection** | Device admin, uninstall protection, re-enable prompts | `DeviceAdminReceiver` |
| **Offline resilience** | Rules cached locally; enforcement works without internet | Room database |

### 4.2 Parent app / dashboard (`apps/parent`)

| Feature | Description |
|---|---|
| **Family setup** | Invite child devices via QR code / pairing code |
| **Dashboard** | At-a-glance screen time, location, recent alerts |
| **Rule editor** | App blocks, schedules, categories, time limits |
| **Live controls** | Pause internet, lock device, request check-in |
| **Alerts inbox** | View AI-flagged risks with context and recommended actions |
| **Usage reports** | Daily/weekly summaries per child and device |

### 4.3 Threat detection (764 / Com network defense)

SproutShield must detect and alert on the grooming and coercion tactics used by violent online networks such as **764** and the broader **Com** ecosystem. See `docs/THREAT_INTEL_764.md` for the full intelligence brief.

Required detection layers:

| Layer | Capability | Example signals |
|---|---|---|
| **Cross-platform chat monitoring** | Observe messages across the apps a child uses (where technically and legally permissible on a parent-managed device). | Discord, Telegram, Snapchat, Instagram, TikTok, Roblox, Minecraft, Kik, SMS |
| **Grooming pattern detection** | Flag conversations that push a child from public apps to private channels, request intimate images, or use love-bombing and rapid trust-building. | "add me on Discord/Telegram", "send to receive", "want to trade pictures?" |
| **Sextortion and coercion alerts** | Detect threats to share images, demands for secrecy, and pressure to self-harm or harm others. | "I'll send this to your friends", "cut yourself or I'll post it", "don't tell your parents" |
| **Network/cell indicators** | Flag references to known groups, manuals, and symbols. | 764, CVLT, Court, Kaskar, Harm Nation, Sextortion Handbook, Suicide Guide, cut/fan signs |
| **Image risk analysis** | On-device scanning for self-harm, cut signs, and sexual imagery involving minors. | Privacy-preserving ML on local photos/screenshots |
| **Behavioral anomalies** | Detect new private apps, late-night spikes, hidden screens, and unknown contacts sending gifts or currency. | New Telegram/Discord install, 3 AM activity burst, Robux transfer |
| **Parent guidance** | Every high-severity alert includes clear next steps and reporting resources. | NCMEC CyberTipline, FBI IC3, 988 / Crisis Text Line |

**Privacy constraints:** Sensitive analysis runs on-device. Only high-confidence, non-explicit alert context is sent to the parent dashboard.

### 4.4 Backend / sync server (`services/server`)

|| Feature | Description |
|---|---|---|
| **Pairing & auth** | Parent accounts, child device pairing tokens, JWT sessions |
| **Policy sync** | Push rules to child devices; versioned policy documents |
| **Alert ingestion** | Receive high-priority alerts when device is online |
| **Family management** | Profiles, devices, roles |
| **Web dashboard** | Same functionality as parent app in browser |

---

## 5. Technical Architecture

### 5.1 High-level diagram

```
┌─────────────────┐      HTTPS/WSS      ┌──────────────────────┐
│  Parent Phone   │ ◄──────────────────► │  SproutShield Server │
│  (Android/Web)  │                      │  Next.js + SQLite    │
└─────────────────┘                      └──────────┬───────────┘
       ▲                                            │
       │           pairing / policy / alerts        │
       ▼                                            │
┌─────────────────┐      (default local-only)      │
│  Child Phone    │ ◄───────────────────────────────┘
│  (Android)      │      optional cloud relay
└─────────────────┘
```

### 5.2 Technology stack

| Layer | Technology | Rationale |
|---|---|---|
| Child app | **Kotlin + Jetpack Compose**, minSdk 28 (Android 9) | Modern Android UI; broad device support; native access to Accessibility/VPN/Location APIs |
| Parent dashboard (Web) | **Next.js 15 + React + TypeScript + Tailwind CSS** | Familiar stack (matches recipe-site / budget-planner); SSR/SSG; easy self-host |
| Backend API | **FastAPI** (Python) | Clean async/ML/LLM integration, simple Docker image, great Python ML ecosystem |
| Database | **SQLite** (server) / **Room** (child app) | Lightweight, file-based, fits self-hosting model |
| Real-time | **WebSocket** or **Server-Sent Events** | For live location and push-alerts fallback |
| Push notifications | **Firebase Cloud Messaging** (optional) | Free tier sufficient for MVP |
| On-device ML | **TensorFlow Lite** + **Google ML Kit** | Text classification, image safety scoring |
| Local LLM | **Ollama** (Docker) | Free, private, no API keys needed |
| External LLM gateway | **LiteLLM** (optional Docker) | One endpoint for OpenAI, Anthropic, local models, etc. |
| Build / CI | **GitHub Actions** | Automated tests, APK builds, Docker image |
| Packaging | **Docker + Docker Compose** | One-command setup for every stack variant |

### 5.3 Recommended repo layout

```
sproutshield/
├── README.md
├── SPEC.md
├── LICENSE
├── CONTRIBUTING.md
├── CODE_OF_CONDUCT.md
├── docker-compose.yml              # Minimal: backend + web + SQLite
├── docker-compose.full.yml         # Everything: + Ollama + LiteLLM
├── docker-compose.litellm.yml      # Backend uses external LLMs via LiteLLM
├── docker-compose.override.yml.example
├── .github/
│   ├── workflows/
│   │   ├── android.yml             # Build child/parent apps
│   │   └── web.yml                 # Build & test server/dashboard
│   └── ISSUE_TEMPLATE/
│       ├── bug_report.md
│       └── feature_request.md
├── apps/
│   ├── child-android/              # Kotlin child app
│   └── web/                        # Next.js parent dashboard
├── services/
│   ├── server/                     # FastAPI backend
│   └── litellm/                    # LiteLLM proxy config (optional)
├── packages/
│   └── shared-models/              # Shared TS/Kotlin data contracts
├── docs/
│   ├── SETUP.md
│   ├── ARCHITECTURE.md
│   ├── LLM_INTEGRATION.md
│   ├── privacy-model.md
│   └── play-store-policy.md
└── scripts/
    ├── setup.sh                    # One-command dev setup
    ├── dev-server.sh
    └── release-apk.sh
```

### 5.4 Core Android components

| Component | Purpose |
|---|---|
| `SproutAccessibilityService` | Detect foreground apps, enforce app blocks, read browser URLs for filtering |
| `SproutVpnService` | Local DNS-filtering VPN; blackholes blocked domains; no traffic leaves device |
| `ScreenTimeTracker` | Records app usage via `UsageStatsManager` |
| `LocationTracker` | Periodic location updates and geofence events |
| `RiskScanner` | On-device scan of SMS/notifications/images for flagged categories |
| `PolicySyncWorker` | Pulls latest rules from server and applies them |
| `AdminReceiver` | Device admin for tamper resistance |

---

## 6. Data Model (MVP)

### 6.1 Server-side entities

```
User
├── id, email, name, createdAt
└── families (many-to-many)

Family
├── id, name
├── members[] → User + role (parent / child)
└── devices[] → Device

Device
├── id, familyId, childUserId
├── name, platform, osVersion
├── pairingTokenHash
└── policies[] → Policy (active + history)

Policy
├── id, deviceId, version
├── appRules[]   { packageName, allowed, schedule, dailyLimitMinutes }
├── webRules[]   { category, action }
├── timeRules[]  { bedtimeStart, bedtimeEnd, schoolDays }
└── locationRules[] { geofences[] }

Alert
├── id, deviceId, familyId, childUserId
├── category (bullying, explicit, self-harm, location, etc.)
├── severity, timestamp, summary
└── encryptedContext (optional; decryptable only by parent device)
```

### 6.2 On-device entities (Room)

```
LocalPolicy
├── version, fetchedAt
├── appRulesJson, webRulesJson, timeRulesJson

UsageSession
├── packageName, startTime, endTime, durationMs

BlockedAttempt
├── packageName/url, timestamp, reason

AlertQueue
├── id, payload, createdAt, synced
```

---

## 7. API Specification (Server)

Base path: `/api/v1`

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/auth/register` | Parent registration |
| `POST` | `/auth/login` | Parent login (JWT) |
| `POST` | `/families` | Create family |
| `GET`  | `/families/:id` | Get family with members/devices |
| `POST` | `/devices/pair` | Pair child device via code |
| `GET`  | `/devices/:id/policy` | Child app fetches active policy |
| `PUT`  | `/devices/:id/policy` | Parent updates policy |
| `POST` | `/devices/:id/alerts` | Child app uploads alert |
| `GET`  | `/families/:id/alerts` | Parent lists alerts |
| `GET`  | `/devices/:id/location` | Latest location |
| `POST` | `/devices/:id/check-in` | Child checks in |

WebSocket channel: `/ws/families/:id` for live location and command push.

---

## 8. Security & Privacy Model

### 8.1 Data minimization
- Policy enforcement happens on the child device.
- Web filtering uses a **local VPN**; no browsing content is uploaded.
- Risk alerts send only category + confidence + a short snippet, not full message histories.
- LLM analysis runs **on-device** or in **local Ollama** by default; external providers are strictly opt-in.
- Location history is stored only on the parent device / self-hosted server by default.

### 8.2 Encryption
- All server communication over TLS.
- Optional E2E encryption for alert context using parent public keys.
- Device pairing uses short-lived codes + token exchange.

### 8.3 Permissions & consent
- AccessibilityService and VPNService require explicit in-app disclosure before system prompt.
- Child sees a persistent notification that the device is supervised.
- Device admin permission explained to parent during onboarding.

### 8.4 Compliance
- **COPPA** (US): no data collection from under-13 without verifiable parental consent; self-hosting model helps.
- **GDPR** (UK/EU): lawful basis is consent/contract; data portability and deletion supported.
- **Google Play Families Policy** and **VpnService/AccessibilityService policies** must be followed precisely.

---

## 9. Go-to-Market & Monetization

### 9.1 Distribution
- Public GitHub releases with signed APKs.
- Google Play submission for broader reach (requires policy compliance narrative).
- F-Droid alternative build without proprietary FCM.

### 9.2 Funding model (non-exclusive)

Core safety features are **free to self-host and source-available forever**.

| Offering | Price | Purpose |
|---|---|---|
| **Self-hosted** | Free | Full source, unlimited devices, host your own server |
| **Managed hosting** | Donation / pay-what-you-can | Optional hosted server for non-technical families |
| **Support & consulting** | Variable | Paid support for schools, foster groups, etc. |

All revenue is reinvested in keeping the project free and improving on-device / local ML capabilities.

### 9.3 Differentiation messaging
- “Bark charges $99/year and reads your child’s messages through their cloud. SproutShield is free, alerts you using on-device AI, and keeps the rest private.”
- “Qustodio gives you controls but no insight into social chats. SproutShield gives you both — without storing everything.”

---

## 10. MVP Roadmap

| Phase | Duration | Deliverable |
|---|---|---|
| **Phase 0: Foundation** | 2 weeks | Repo, CI, child app skeleton, server scaffold |
| **Phase 1: Screen Time + App Blocking** | 3 weeks | Usage tracking, schedules, per-app limits, block screen |
| **Phase 2: Web Filtering** | 2 weeks | Local VPN DNS filter, category lists, safe search |
| **Phase 3: Location + Check-ins** | 2 weeks | GPS tracking, geofences, parent dashboard map |
| **Phase 4: Risk Alerts** | 3 weeks | On-device SMS/notification/image scanning, alert inbox |
| **Phase 5: Polish & Release** | 2 weeks | Onboarding, Play Store submission, docs, signed APKs |

**Total MVP estimate:** ~12 weeks part-time (15–20 hrs/week).

---

## 11. Risks & Mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Google Play rejects Accessibility/VPN use | High | Build clear policy-disclosure screens; offer F-Droid/APK sideload alternative |
| Child uninstalls app | High | Device admin + uninstall protection + persistent notification |
| Battery drain from VPN/location | Medium | Optimize DNS filter; use fused location with balanced power mode |
| iOS not supported | Medium | Position as Android-first; investigate iOS Screen Time API for v2 |
| False-positive alerts | Medium | Calibrate ML thresholds; let parent tune sensitivity per category |
| Privacy backlash | Medium | Be transparent; default self-host; publish security whitepaper |

---

## 12. Success Metrics

- **Technical:** APK installs via GitHub; crash-free rate >99%.
- **Adoption:** 100+ active families in first 6 months.
- **Engagement:** Parent opens dashboard ≥3x/week.
- **Safety:** Alert open rate ≥60%; false-positive complaint rate <5%.
- **Sustainability:** 10+ paid cloud subscribers by month 6.

---

## 13. Open Questions / Decisions

1. ✅ **Backend framework:** FastAPI chosen for clean ML/LLM integration and Docker simplicity.
2. ✅ **Cross-platform parent app:** Web dashboard for MVP; native parent app deferred.
3. **ML model source:** Use Google ML Kit toxicity classifier first, or train a custom TFLite model?
4. **Push strategy:** FCM for convenience, or pure WebSocket to avoid Google services?
5. **Docker variants:** Confirm which compose profiles we ship first (minimal, full, litellm-only).
6. **Contributor outreach:** Which open-source parenting/digital-wellness projects should we collaborate with first?

---

## 14. Next Steps

1. Approve product name and stack decisions.
2. Create `apps/child-android` skeleton with Jetpack Compose.
3. Set up server scaffold in `services/server` (Next.js or FastAPI).
4. Implement pairing flow: QR code / pairing code between parent dashboard and child app.
5. Build Phase 1: screen-time tracking and app blocking.
