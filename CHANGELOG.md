# Changelog

Versions follow `0.minor.patch`. While below 1.0, a minor bump can break the extension contract ([ADR 0001](docs/adr/0001-separate-repos-with-hooks.md)).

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
