# Data rules: mywhoosh-sync

Last updated: 2026-12-14 · Reason: start of the fixed set

Everything stays on the user's own machine, in the data directory (`M2G_HOME`, default `~/.mywhoosh-sync`). No hosting, no analytics, no telemetry. Health data counts as special-category data under Art. 9 GDPR.

| Data | Category | Purpose | Retention | Where | Encrypted |
|---|---|---|---|---|---|
| Raw MyWhoosh FIT files (heart rate, power, cadence) | Sensitive, Art. 9 | History; MyWhoosh overwrites its own file | Indefinite | `archive/` | **no (open)** |
| Cleaned FIT files | Sensitive, Art. 9 | Upload to Garmin | Indefinite | `clean/`, `to_upload/` | **no (open)** |
| Imported files (Strava archive, downloads) | Sensitive, Art. 9 | Older rides | Until the user removes them | `inbox/` | no |
| Ledger: what was uploaded, matches | Personal (activity metadata) | No duplicates | Indefinite | `ledger.db` | **no (open)** |
| Credentials and tokens | Secret | Access to Garmin and MyWhoosh | Until logout or expiry | `.env.local`, `personal_token.json`, `mywhoosh_token.json`, `garmin_tokens/` | no; owner-only file modes |
| Body data from Garmin (HRV, sleep, Body Battery) | Sensitive, Art. 9 | Shown in the app | Not stored: fetched on request | Memory | n/a |
| Audit log | Technical, no personal data | Changes and refused attempts | Indefinite | Data directory, hash chain | no |
| Sync log | Technical | Troubleshooting | Indefinite | `sync.log` | no |

## Rules

- No personal data in logs, fixtures or the repository. Tests generate FIT files (`tests/make_fit.py`).
- The user can delete everything by removing the data directory. A built-in "delete all" is open.
- Data processors: none. Data goes only to Garmin (upload) and is read from Garmin and MyWhoosh on the user's behalf, under their own accounts.
- Uploads use `import_activity`, which does not re-share to Strava.
