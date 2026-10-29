# 0002 Read via the official Personal API, upload via the unofficial login

- Status: Accepted
- Origin: Proposed

## Context

Garmin offers an official, read-only Personal API (key created by the user). There is no official way for an individual to upload activities. The community library python-garminconnect can upload with the normal Garmin login, but Garmin can block or change it at any time (429 errors, MFA changes).

## Decision

Reading and uploading are separate backends. Reading (what is in Garmin, upload verification, training load, HRV, sleep, Body Battery, gear, weather) prefers the Personal API. Uploading uses the login token. Without a login, new rides are prepared as files in `to_upload/` for manual import. A CSV export from Garmin Connect is the fallback for reading.

## Consequences

- Duplicate checks keep working when the unofficial upload breaks.
- Two credentials to set up; the interface explains both.
- The upload path can break without notice. The README says so under Limits.
