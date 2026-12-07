# SproutShield Hosting Options

> Every parent should be able to protect their child online, regardless of income or technical skill. This document maps realistic ways to run SproutShield — from a spare Raspberry Pi at home to a fully managed cloud account.

## Quick recommendation

| Who | Best starting option | Approximate cost | Effort |
|---|---|---|---|
| Technical parent with a home server / NAS / Pi | Docker Compose at home + Cloudflare Tunnel | ~£8–£12/year for a domain | Low |
| Technical parent without a static IP / behind CGNAT | Docker Compose at home + Cloudflare Tunnel | ~£8–£12/year for a domain | Low |
| Parent comfortable following cloud setup guides | Oracle Cloud **Always Free** tier | £0 | Medium |
| Parent who wants a cheap always-on server | Fly.io (~$5/mo credit) or Hetzner CX23 (~€5.99/mo) | ~£4–£6/month | Low |
| Parent who wants “just sign in” | Managed SproutShield hosting (community/donation model) | Pay-what-you-can / free core | Lowest |

For the **MVP**, SproutShield is a FastAPI backend with a SQLite database. That makes it easy to move between all of these options — you are not locked into one provider.

---

## 1. Self-host at home (technical parents)

The simplest path if you already have a computer, NAS, or Raspberry Pi running at home.

### What you need

* A machine that stays on (PC, Intel NUC, Synology/QNAP NAS, Raspberry Pi 4/5, old laptop).
* Docker and Docker Compose installed.
* A domain name if you want remote access (see Cloudflare Tunnel below).

### How it works

```bash
git clone https://github.com/sproutshield/sproutshield.git
cd sproutshield
cp docker-compose.override.yml.example docker-compose.override.yml
# edit docker-compose.override.yml to set a real JWT_SECRET
docker compose up -d
```

The backend runs on `http://localhost:8000`, the web dashboard on `http://localhost:3000`.

### Pros

* Fully private — no cloud provider sees your child’s data.
* Truly free after hardware cost.
* Fast local network speed for child-device traffic.

### Cons

* Requires the machine to stay on.
* Home internet upload speed may limit remote dashboard use.
* Without extra setup, the dashboard only works on your home network.

### Make it reachable remotely with Cloudflare Tunnel

[Cloudflare Tunnel](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/) creates an **outbound-only** encrypted tunnel from your home server to Cloudflare’s edge. You do **not** need to open ports on your router or have a static IP.

Rough steps:

1. Add your domain to a free Cloudflare account.
2. Install `cloudflared` on your home server.
3. Create a tunnel and configure a public hostname (e.g. `sproutshield.yourdomain.com`) pointing to `http://localhost:8000`.
4. Run `cloudflared` as a system service.

Cloudflare Tunnel is **free** for this use case. You only pay for the domain name (~£8–£12/year). Cloudflare Access can also add a free login screen in front of the dashboard for extra protection.

See [`docs/SETUP_CLOUDFLARE_TUNNEL.md`](SETUP_CLOUDFLARE_TUNNEL.md) for a copy-paste guide.

---

## 2. Free cloud VPS: Oracle Cloud Always Free

Oracle Cloud’s **Always Free** tier is currently the most generous genuinely-free compute offer from a major cloud provider.

### What you get (free forever, as of late 2024)

* Up to **4 Ampere ARM cores + 24 GB RAM** (as one big VM or split).
* **200 GB** block storage.
* **10 TB/month** outbound data transfer.

### How it works

Spin up an Ubuntu VM, install Docker, clone SproutShield, and run `docker compose up -d`. Point a domain (or Oracle’s free subdomain) at the VM.

### Pros

* £0 ongoing cost.
* Enough resources for many families on one VM.
* Real server, so child apps and dashboard can both reach it 24/7.

### Cons

* Requires signing up for an Oracle account with a payment card (for verification only — not charged while in free tier).
* Setup is more involved than a managed PaaS.
* Accounts can be terminated if Oracle suspects abuse; keep backups.

### When to choose this

Best if you want a **free, always-on server** and do not mind a one-time setup tutorial.

See [`docs/SETUP_ORACLE_CLOUD.md`](SETUP_ORACLE_CLOUD.md) for a complete copy-paste guide and [`scripts/setup-oracle-cloud.sh`](../scripts/setup-oracle-cloud.sh) for automated server setup.

---

## 3. Simple container PaaS: Fly.io, Railway, Render

These services let you deploy a Docker container with one command. They are easier than Oracle Cloud but the free tiers have important limits.

### Fly.io

* **Free allowance**: $5/month credit with a card on file; covers a small always-on shared-CPU VM.
* **Deployment**: `fly launch` / `fly deploy` from a Dockerfile.
* **Persistent storage**: 3–5 GB volume available.
* **Best for**: Small, always-on container apps. The cheapest realistic always-on option.

### Railway

* **Free allowance**: ~$1/month credit; services sleep after inactivity.
* **Deployment**: Git push triggers deploy.
* **Best for**: Demos and low-traffic testing. Not ideal for a 24/7 child-agent backend.

### Render

* **Free allowance**: 750 web-service hours/month (roughly one always-on service) but **sleeps after 15 minutes of inactivity**.
* **Managed Postgres**: free for 30 days only.
* **Best for**: Static sites and prototypes. Sleeping is a problem for child agents that must stay connected.

### Important note for SQLite

The SproutShield MVP uses SQLite. On Fly.io you can attach a persistent volume for the database file. On Render/Railway the free filesystem is ephemeral, so SQLite will be lost on redeploy unless you use a managed database or persistent volume (which may not be free).

### When to choose these

Choose Fly.io if you want an **easy, cheap, always-on container** (~$2–5/month).
Choose Railway/Render mainly for **testing or frontend hosting**, not production child-agent traffic.

---

## 4. Managed database path: Supabase / Neon / Railway Postgres

If we later want to move from SQLite to PostgreSQL (for multi-region scaling or easier backups), several providers offer a free Postgres tier:

| Provider | Free Postgres | Limitations |
|---|---|---|
| Supabase | 500 MB storage | Good free tier; requires network egress awareness |
| Neon | 0.5 GB storage, 190 compute hours/month | Serverless Postgres, pauses after inactivity on free tier |
| Railway Postgres | Available on Hobby plan | Not free long-term |

For the MVP, SQLite keeps the stack simple and free. We can add an optional `docker-compose.postgres.yml` later for parents who prefer Postgres.

---

## 5. Serverless / edge option: Cloudflare Workers + Durable Objects

Cloudflare Workers can run code at the edge and [Durable Objects now include SQLite storage](https://blog.cloudflare.com/sqlite-in-durable-objects/). This is an interesting **future architecture** for SproutShield.

### Free tier (Workers Free)

* 100,000 Worker requests/day.
* 100,000 Durable Object requests/day.
* 13,000 GB-seconds of DO compute duration/day.
* 5 GB total SQLite storage.
* 5 million rows read/day, 100,000 rows written/day.

### Why it is attractive

* No server to manage at all.
* Data lives close to the user (global edge).
* SQLite-in-DO is fast and consistent.
* Tunnels, Access, Pages, and R2 storage are all in the same ecosystem.

### Why it is not the MVP path

* Cloudflare Workers primarily supports JavaScript/TypeScript/Rust/C. Python support is limited to WebAssembly/Pyodide and is not a natural fit for FastAPI/SQLAlchemy.
* Moving the backend would require a significant rewrite or a separate Python worker calling Workers for state.
* The free tier storage limits (5 GB total) may eventually be tight for many families.

### Recommendation

Keep this as a **v2/v3 architecture option** once the core product is proven. It could be the basis of a very low-cost managed SproutShield service.

---

## 6. Managed SproutShield hosting (non-technical parents)

The easiest possible experience for a parent who does not want to run anything themselves.

### Vision

A non-profit or community-funded managed service where a parent can:

1. Sign up at `sproutshield.org`.
2. Get a private backend instance (or tenant) automatically provisioned.
3. Install the child app, pair with a code, and start protecting.

### Funding model ideas

* **Core features free forever** — matching the project’s mission.
* **Pay-what-you-can** donations for families who can afford it.
* **Optional paid tiers** for extras like extra storage, advanced LLM features, or family-wide bundles.
* Grants from child-safety organisations, governments, or foundations.

### Hosting stack for the managed service

* Shared Kubernetes, Coolify, or CapRover cluster on Hetzner/OVH/Oracle Cloud to keep costs low.
* Per-family SQLite database or shared Postgres.
* Cloudflare in front for DNS, TLS, DDoS protection, and Access login.

---

## Decision matrix

| Need | Recommended option | Why |
|---|---|---|
| Free and private | Home server + Cloudflare Tunnel | No cloud hosting bills; data stays at home |
| Free and always-on | Oracle Cloud Always Free | Most generous free compute |
| Easiest setup, willing to pay small amount | Fly.io or Hetzner VPS | One-command deploy or cheap stable VM |
| Easiest for non-technical parents | Managed SproutShield service | Sign up and go; funded by donations/grants |
| Global edge / serverless ideal | Cloudflare Workers + DO SQLite | Future architecture; requires backend rewrite |

---

## Security notes

* **Self-hosted + Cloudflare Tunnel** is generally the most privacy-preserving: your child’s alerts and location data never sits on a third-party server unless you put it there.
* **Cloud-hosted options** require trusting the provider. Choose providers with strong data-protection policies and encrypt backups.
* Always use HTTPS (Cloudflare and PaaS providers handle this automatically).
* Rotate the `JWT_SECRET` and never use the default placeholder in production.
* Keep the backend, Docker images, and child apps updated.

---

## What we should build next

To make these options real, the following concrete items are recommended:

1. **Cloudflare Tunnel setup script** — `scripts/setup-cloudflare-tunnel.sh` (see [`SETUP_CLOUDFLARE_TUNNEL.md`](SETUP_CLOUDFLARE_TUNNEL.md)). ✅
2. **One-click deploy buttons** for Fly.io and Railway in the README.
3. **An `oracle-cloud` install guide** for the Always Free ARM VM. ✅
4. **A managed-service design doc** once the core apps reach beta, outlining multi-tenant provisioning and cost estimates.
5. **Evaluate a Cloudflare Workers backend** as a future v2/v3 milestone after the FastAPI MVP is stable.

---

## Sources and further reading

* Cloudflare Tunnel docs: https://developers.cloudflare.com/tunnel/
* Cloudflare Durable Objects pricing/limits: https://developers.cloudflare.com/durable-objects/platform/pricing/
* SQLite in Durable Objects: https://blog.cloudflare.com/sqlite-in-durable-objects/
* Oracle Cloud Always Free: https://www.oracle.com/uk/cloud/free/
* Fly.io pricing: https://fly.io/pricing
* Railway pricing: https://railway.com/pricing
* Render pricing: https://render.com/pricing
* Supabase pricing: https://supabase.com/pricing
