# Architecture

Technical overview of mywhoosh-sync. Decisions and their reasons are in [adr/](adr/README.md); behaviour and rules for users are in [functional.md](functional.md).

## Context

```mermaid
flowchart LR
  MW[MyWhoosh app<br/>local FIT file] --> S
  MWC[MyWhoosh cloud<br/>unofficial API] --> S
  INB[inbox/<br/>Strava archive, downloads] --> S
  S[mywhoosh-sync<br/>127.0.0.1:8787] -- read: Personal API --> G[(Garmin Connect)]
  S -- upload: login token --> G
  S -. CSV fallback .-> F[to_upload/]
  U[You, in the browser] --> S
  R[Ridebase<br/>optional extension] -. hooks .-> S
```

## Modules (`m2g/`)

| Module | Responsibility |
|---|---|
| `paths` | Data folder (`M2G_HOME`, default `~/.mywhoosh-sync`) and its sub-folders |
| `envfile` | Loads `.env` from the working directory and `.env.local` from the data folder |
| `fitio` | Read and summarise FIT files; clean-up (averages, temperature); optional device id ([ADR 0003](adr/0003-upload-as-edge-device.md)) |
| `plan` | Scan local rides (MyWhoosh, archive, inbox, cloud), match them with Garmin activities ([ADR 0004](adr/0004-matching-and-duplicates.md)), build the plan per ride |
| `ledger` | SQLite record of what happened to each ride ([ADR 0006](adr/0006-archive-and-ledger.md)) |
| `garmin` | Read backends (Personal API, login, CSV), uploader, gear and weather reads, combined behind one backend |
| `mywhoosh_cloud` | Unofficial MyWhoosh API client; endpoints can be overridden without a release |
| `body` | Training load (acute vs chronic), estimate for rides missing in Garmin, recovery data |
| `autorun` | Background cycle: fetch new rides, optionally upload rides with no match |
| `server` | Local HTTP server and JSON API; extension hooks ([ADR 0001](adr/0001-separate-repos-with-hooks.md)) |
| `cli`, `schedule` | Command line; Windows scheduled task |
| `static/index.html` | The interface (single file, no build step) |

## Data flow: from ride to Garmin

1. `plan.scan()` reads every local FIT file once (cached by path and modification time) and keys each ride by its UTC start (`plan.ride_key`).
2. The read backend lists Garmin activities for the period; `plan.match()` links rides to activities.
3. `plan.build_plan()` combines the match with the ledger into one row per ride with a state: `new`, `in_garmin`, `garmin_device`, `done`, `failed`, `exported`, `unverified`, `ignored`, `garmin_only`.
4. On upload (`/api/execute` or `sync`), each selected ride is checked again against Garmin, cleaned into `clean/`, uploaded (or exported to `to_upload/`), and written to the ledger.
5. Afterwards Garmin is read again to confirm the ride is there and has training load (`verify`: `verified`, `no_load`, `pending`).

## HTTP API

All routes are JSON under `/api/`. POST needs header `X-M2G: 1` and an allowed `Host` ([ADR 0005](adr/0005-local-only-server.md)).

| Route | |
|---|---|
| `GET /api/plan?from&to` | rows for the period, connection status, checks input |
| `GET /api/body?to` | load series, ratio, notes, recovery |
| `GET /api/ride?key` | power, heart rate and cadence streams of one ride |
| `GET /api/events?since` | background events (new rides, automatic uploads, errors) |
| `POST /api/execute` | upload or export selected rides |
| `POST /api/mark` | ignore, mark as imported, reset |
| `POST /api/inbox` | add a FIT file |
| `POST /api/personal-key`, `/api/login`, `/api/mfa`, `/api/csv` | connect Garmin |
| `POST /api/mywhoosh/login`, `/api/mywhoosh/fetch` | connect and fetch from MyWhoosh |
| `POST /api/device` | set or clear the upload device |

## Extension contract

See [ADR 0001](adr/0001-separate-repos-with-hooks.md). Everything an extension may rely on is pinned in `tests/test_contract.py`.

## Quality checks

- `pytest`: unit and integration tests with generated FIT files and a fake Garmin backend.
- `ruff check .`: errors and likely bugs, not formatting.
- CI (`.github/workflows/test.yml`): lint, and tests on Windows, macOS and Linux with Python 3.12 and 3.13.
- `tests/demo_server.py`: the interface with synthetic rides, for manual checks.
