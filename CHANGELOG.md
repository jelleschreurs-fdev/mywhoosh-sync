# Changelog

Versions follow `0.minor.patch`. While below 1.0, a minor bump can break the extension contract ([ADR 0001](docs/adr/0001-separate-repos-with-hooks.md)).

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
