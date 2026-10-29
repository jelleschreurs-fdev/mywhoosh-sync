# 0007 Clean FIT files before upload

- Status: Accepted
- Origin: Proposed, based on MyWhoosh2Garmin and mw2gc

## Decision

Before upload a copy goes to `clean/` with missing session averages (power, heart rate, cadence) filled in from the records, and temperature removed. The original stays in `archive/`.

## Consequences

- Correct averages in Garmin; no bogus temperature graph.
- The clean-up logic is derived from MyWhoosh2Garmin (GPL-3.0), which is why this project is GPL-3.0-or-later.
