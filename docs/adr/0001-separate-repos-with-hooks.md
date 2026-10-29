# 0001 Keep the sync tool separate; extensions use server hooks

- Status: Accepted (2026-10-29)
- Origin: Owner decision

## Context

The tool grew from "MyWhoosh rides into Garmin" towards a personal training dashboard with gear tracking (Ridebase). The sync part is useful to others and is meant to be published; the dashboard is personal and much larger.

## Decision

Two repositories. `mywhoosh-sync` stays a plain sync tool. Ridebase depends on it and plugs in through a small, explicit contract in `m2g/server.py`:

| Hook | Purpose |
|---|---|
| `EXTRA_GET[path] = fn(handler, query)` | extra GET routes |
| `EXTRA_POST[path] = fn(handler, body)` | extra POST routes (same host and `X-M2G` checks) |
| `FRONTEND = fn(path) -> (bytes, content_type) or None` | serve a different interface |
| `APP_NAME` | name in the start-up message |

Ridebase also uses `paths`, `plan.scan/match/ride_key`, `garmin.GearApi` and `envfile.load`. `tests/test_contract.py` pins all of these.

## Consequences

- The sync stays small and publishable; Ridebase never copies sync code.
- The hooks are module globals. That is simple and fine for one extension per process, not a plugin system.
- Changing anything in the contract is a breaking change: bump the minor version (0.x), note it in the changelog, and update Ridebase's version range.
