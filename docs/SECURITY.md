# Security Policy

## Reporting

Please open a private security advisory on GitHub rather than a public issue.

## What Avenfold does with your data

- Everything runs locally on `127.0.0.1`. No telemetry, no analytics, no crash reporting.
- Files are **moved**, never copied, and only after explicit human approval.
- Sensitive files (keys, credentials, VPN configs, …) are never opened, never classified by any model, and never auto-approved.
- API keys for optional cloud providers live in memory only and are erased when the app closes.
- Cloud classification sends filenames and extensions only, and only when you tick the consent box for that scan.

## Hardening notes

- scrypt password hashing; no plaintext storage.
- CSRF token + SameSite=Strict cookie on every mutation.
- Login rate limiting.
- Loopback binding only.
- Content-Security-Policy, nosniff, no frames.
- HTTPS enforced for cloud API endpoints (plain HTTP allowed only for localhost).
