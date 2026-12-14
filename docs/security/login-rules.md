# Login rules: mywhoosh-sync

Last updated: 2026-12-14 · Reason: start of the fixed set

## The app itself: no accounts

Decision in ADR 0005. One user, local only. Anyone who reaches the port can do everything, including uploading to Garmin.

| Topic | State |
|---|---|
| Authentication | n/a: local, single user |
| Public routes | All routes, for allowed hosts only (`127.0.0.1`, `localhost`, `::1`, plus `M2G_ALLOWED_HOSTS`) |
| State-changing routes | `X-M2G: 1` header plus allowed `Host` |
| Sessions, cookies | None |
| Roles | n/a |
| Opening it to a home network | Explicit opt-in via `M2G_ALLOWED_HOSTS`, with a warning in the README. Only on a trusted network, since there is no login |

## Logins to other services

| Service | Method | Official | Stored |
|---|---|---|---|
| Garmin, reading | Personal API key created by the user | yes, read-only | Key in `.env`; short-lived token in `personal_token.json` (owner only) |
| Garmin, uploading | Account login through python-garminconnect, MFA supported | no, can break | Tokens in `garmin_tokens/` (owner only); password only needed for unattended re-login |
| MyWhoosh | App API with email and password | no | `.env`; token in `mywhoosh_token.json` |

Rules:
- Without a Garmin login the tool keeps working: rides are prepared in `to_upload/` for manual import (ADR 0002).
- Rate limits from Garmin (429) are retried with backoff and then reported. Never retried in a loop.
- Never log a password, token or Personal API key. Not even partially.
- Open: move tokens into the OS keychain (see the Ridebase SOC 2 overview).
