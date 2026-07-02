# Security Policy

## Supported version

Security fixes are applied to the latest revision of `main`.

## Reporting a vulnerability

Please do not open a public issue for a suspected vulnerability or exposed credential.
Use GitHub's private vulnerability reporting feature for this repository instead.

Include the affected file or endpoint, reproduction steps, impact, and any suggested
mitigation. Please avoid accessing data that is not yours and redact secrets from reports.

## Deployment boundary

The web UI and workflow runner are local-first demo services. Keep them bound to a
loopback address unless bearer-token authentication and an HTTPS reverse proxy are
configured. Never commit `.env` files, API keys, Lark resource tokens, or webhook secrets.
