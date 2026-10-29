# 0006 Archive every MyWhoosh file, keep a ledger

- Status: Accepted
- Origin: Proposed

## Context

MyWhoosh overwrites its FIT file after each ride. Older rides are only available from the Strava archive or the MyWhoosh website.

## Decision

Every ride the tool sees is copied to `archive/`. Older files can be dropped in `inbox/`. A SQLite ledger (`ledger.db`) records per ride what happened (uploaded, exported, failed, ignored) and whether Garmin confirmed it.

## Consequences

- History builds up over time and survives MyWhoosh overwriting its file.
- The ledger is the first duplicate check and the source for "reset" in the interface.
