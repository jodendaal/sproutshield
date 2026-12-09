# Contributing to SproutShield

Thanks for taking the time to contribute! SproutShield is a free, source-available family safety and parental control platform, and every contribution — code, docs, design, bug reports, or ideas — helps keep families safer online.

## Code of conduct

Please read and follow our [Code of Conduct](./CODE_OF_CONDUCT.md).

## Are you an AI agent?

If you are an autonomous coding agent helping to build SproutShield, please read [AI_AGENTS.md](./AI_AGENTS.md) first. The short version: **create an issue and assign it to yourself before starting work**, commit often, and keep the MVP path working end-to-end.

## How can I contribute?

### Report bugs
- Check if the issue already exists.
- Open a new issue using the **Bug report** template.
- Include device model, Android version, and steps to reproduce.

### Suggest features
- Open a **Feature request** issue.
- Explain the problem and the proposed solution.
- Mention if you'd like to work on it.

### Contribute code
1. Fork the repository.
2. Create a branch: `git checkout -b feature/your-feature-name`.
3. Make your changes.
4. Add or update tests where possible.
5. Commit with a clear message.
6. Open a pull request against `main`.

### Write documentation
Docs live in `docs/`. If something is hard to set up, please improve it.

### Help others
Answer questions in issues and discussions. It's a great way to contribute without writing code.

## Development setup

The fastest way to get started:

```bash
git clone https://github.com/sproutshield/sproutshield.git
cd sproutshield
./scripts/setup.sh
```

For detailed setup, see [docs/SETUP.md](./docs/SETUP.md).

## Project structure

- `apps/child-android/` — Child device app (Kotlin)
- `apps/web/` — Parent dashboard (Next.js)
- `services/server/` — FastAPI backend
- `services/litellm/` — Optional LiteLLM proxy configuration
- `docs/` — Documentation
- `scripts/` — Helper scripts

## Pull request guidelines

- Keep PRs focused on one thing.
- Explain *why* the change is needed.
- If it changes behaviour, update docs.
- Be kind in review comments.

## Questions?

Open a [Discussion](https://github.com/sproutshield/sproutshield/discussions) or ask in an issue.

Thank you for helping families stay safe online!
