# Security rules: mywhoosh-sync

Last updated: 2026-12-16 · Reason: secret protection

Rules for the base server and the sync. Ridebase builds on this server and adds its own rules in its repository (`docs/security/security-rules.md`). The SOC 2 overview for both lives in Ridebase (`docs/security/soc2.md`).

| # | Rule | Why | How to test |
|---|---|---|---|
| S1 | Credentials only in `.env` / `.env.local` or the data directory, never in the repo, logs or fixtures | The repo is public | Three layers: `.gitignore` (also `*.p8`, `*.pem`, `.env.*`), pre-commit hook `.githooks/pre-commit` blocking sensitive files and filled-in secrets, and gitleaks on GitHub on every push (`.github/workflows/secrets.yml`). History scanned 2026-12-16: clean |
| S2 | Token files readable by the owner only (`paths.harden_secrets`, macOS/Linux) | Tokens give access to the Garmin account | `tests/test_core.py` |
| S3 | Server binds to `127.0.0.1` by default (`M2G_BIND`) | Nothing reachable from the network | Default in `server.py`; no test on the default yet (**open**) |
| S4 | Every request checks `Host` against `ALLOWED_HOSTS` | Blocks DNS rebinding | Request with a foreign `Host` → 403 |
| S5 | Every POST needs `X-M2G: 1` | CSRF: other websites cannot set custom headers without CORS | POST without the header → 403, logged in the audit log |
| S6 | Request bodies over 31 MB are refused before reading (`MAX_BODY`) | Memory exhaustion | Test with a large `Content-Length` |
| S7 | Security headers on every response: CSP, `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Permissions-Policy`, COOP, CORP | Browser hardening | Header test |
| S8 | The base CSP still allows `'unsafe-inline'` scripts and Google Fonts. Ridebase overrides it with a strict one | The standalone page uses inline script | **open**: move the inline script into a file and host fonts locally |
| S9 | All outbound traffic over HTTPS (Garmin, MyWhoosh, manifest) | Transport | Manifest entries without `https://` are dropped |
| S10 | Endpoints from the online manifest (`M2G_ENDPOINTS_URL`) may only point to `*.mywhoosh.com` | Otherwise a tampered manifest could send the MyWhoosh password to another host | present since 0.2.12: `_mywhoosh_url`, test `test_manifest_only_allows_mywhoosh_hosts` |
| S11 | Error messages to the browser contain no paths, stack traces or tokens | No internal details | Review per new route |
| S12 | Dependencies pinned in `pyproject.toml`; `ruff` and `pytest` in CI on three OSes | Supply chain, regressions | `.github/workflows/test.yml` |
| S13 | `pip-audit` before every release | Python dependencies are not scanned | **open** |
