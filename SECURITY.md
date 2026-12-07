# Security policy

SproutShield protects children online, so we take security seriously.

## Supported versions

| Version | Supported |
|---------|-----------|
| 0.1.x (MVP) | Security fixes only |
| < 0.1.0   | Not supported |

## Reporting a vulnerability

Please do **not** open a public issue for security problems.

Instead, report privately via [GitHub Security Advisories](https://github.com/sproutshield/sproutshield/security/advisories/new).

We will:
1. Acknowledge the report within 72 hours.
2. Investigate and share a fix timeline.
3. Credit the reporter (with permission) in the release notes.

## Security practices for self-hosters

- Change the default `JWT_SECRET` and `ADMIN_PASSWORD` before exposing the server to the internet.
- Keep Docker images and dependencies up to date.
- Run behind HTTPS; use a reverse proxy or Cloudflare Tunnel.
- Place the `docker-compose.override.yml` in `.gitignore` and never commit secrets.
- Review the branch protection and CI checks before merging external contributions.

## Threat model

The MVP assumes a trusted parent manages the server. The child device is considered
partially untrusted: it stores an auth token that can submit alerts and location.
Future releases will add certificate pinning, tamper detection, and stronger
on-device key storage.
