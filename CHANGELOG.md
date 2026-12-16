# Changelog

Versions follow `0.minor.patch`. While below 1.0, a minor bump can break the extension contract ([ADR 0001](docs/adr/0001-separate-repos-with-hooks.md)).

## 0.2.12 (2026-12-16)

### Security
- The online endpoint manifest (`M2G_ENDPOINTS_URL`) only accepts `https://` URLs on `mywhoosh.com` or a subdomain, without credentials in the URL. Before, any `https://` URL was accepted, so a tampered manifest could send the MyWhoosh login elsewhere. Ignored entries are logged.
- Fixed set of security docs in `docs/security/`.

## 0.2.11 (2026-11-15)

### Security
- Audit log (`audit.log` in the data folder): server start, every POST (path and result) and every refused request (wrong host, missing CSRF header, too large). Technical fields only, never request content or personal data. Each line carries the hash of the previous one; `audit.verify()` finds the first altered or removed line.
- Security headers on every response: Content-Security-Policy (overridable through `server.CSP`), `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, `Cross-Origin-Opener-Policy`, `Cross-Origin-Resource-Policy`.
- POST bodies above 31 MB are refused before reading (was: read first, then refused).
- On macOS/Linux, credential and token files are made owner-only at start.

## 0.2.10 (2026-11-15)

### Added
- `activity_details(id)` on the Garmin readers and `details_from_json()`: the activity's time series (heart rate, speed, elevation, cadence, power, distance), averaged down to at most 300 points.

## 0.2.9 (2026-11-15)

### Added
- More per-activity numbers from Garmin's activity list: moving time, average and max speed, elevation gain, max heart rate, cadence, calories and stride length.
- `activity_splits(id)` on the Garmin readers: laps as recorded by the device (per km for runs by default).

## 0.2.8 (2026-11-10)

### Added
- `shoe_gear()` on the Garmin readers: running shoes from Garmin gear, with Garmin's own distance limit when set. `bike_gear()` shares the same code.

## 0.2.7 (2026-11-10)

### Added
- Ride streams (`/api/ride`) include an elevation profile (`alt`) when the ride had real elevation changes; flat trainer rides keep an empty list.

## 0.2.6 (2026-11-10)

### Added
- Garmin activities keep their power curve (`power_best`, best average power per duration as Garmin stores it), unless the activity is excluded from power curve reports. Used to estimate critical power across all rides.
- `probe` lists up to 300 field names per source instead of 80.

## 0.2.5 (2026-11-10)

### Changed
- `probe` kijkt nu bij de Personal API én de Garmin-login, en toont welke velden de activiteitenlijst levert.

## 0.2.4 (2026-11-10)

### Added
- `mywhoosh-sync probe` (ook `ridebase probe`): inventaris voor de coach. Kijkt welke Garmin-gegevens bereikbaar zijn (trainingsstatus, gereedheid, HRV, VO2max, FTP, zones, agenda, gevoel per activiteit) en bewaart alleen veldnamen en aantallen, geen waarden. Uit je eigen ritten van de laatste 90 dagen: beste vermogens over 3, 7, 12 en 20 min en een CP-schatting. Rapport in `~/.mywhoosh-sync/probe.json`.

## 0.2.3 (2026-11-09)

### Added
- Readable local address: the app is also reachable at `http://<app name>.localhost:8787/` (for example `ridebase.localhost`). Browsers resolve `*.localhost` to the computer itself, so nothing opens to the network. The old `127.0.0.1` address keeps working.

## 0.2.2 (2026-11-01)

### Changed
- Token validity is read from the token (JWT `exp`) instead of a fixed 30 days, so the tool no longer logs in early, which could clash with a ride.
- A token with less than 3 days left is renewed right after a successful fetch. If MyWhoosh is in use, the old token is kept and no busy note appears.

## 0.2.1 (2026-11-01)

### Fixed
- Fetching from MyWhoosh while you ride on another device failed with "You are already logged in from another device" and stayed as a red error. That message now means *in use*: no error, no forced login, a retry every 20 minutes. Old saved errors of this kind are cleared.

### Changed
- The saved MyWhoosh token is reused until MyWhoosh rejects it (at most 30 days) instead of 6 hours, so logins, and clashes with a running ride, are rare.

## 0.2.0 (2026-10-29)

### Changed
- Gear and bike tracking moved to Ridebase (a separate repository). This package is a sync tool again.

### Added
- Extension hooks in the server: `EXTRA_GET`, `EXTRA_POST`, `FRONTEND`, `APP_NAME`, pinned by `tests/test_contract.py`.
- Lint with ruff in CI.
- Documentation: architecture, functional description, decision records.

## 0.1.0

- First version: compare and upload MyWhoosh rides to Garmin Connect, ledger, archive, Personal API, MyWhoosh cloud fetch, body impact, Docker, scheduled task.
