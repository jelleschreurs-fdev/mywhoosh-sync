# 0004 Matching thresholds and three duplicate checks

- Status: Accepted (checks); Assumption (thresholds)
- Origin: Proposed

## Context

The same ride can exist twice: a MyWhoosh file and an activity from a watch or bike computer, started a few minutes apart. Uploading it again creates a duplicate in Garmin and double training load.

## Decision

A local ride matches a Garmin activity when the start is within 2 minutes (`EXACT_S = 120`, "same ride") or when the two overlap for at least half of the shorter one (`OVERLAP_RATIO = 0.5`, "probably the same ride"). Each ride matches at most one activity, closest first.

Before every upload three checks run: the local ledger, a fresh overlap check against Garmin, and Garmin's own duplicate response. Automatic upload (`auto`, daemon) only uploads rides with no match at all.

## Consequences

- 2 minutes and 50% are judgement values, not measured. A short warm-up recorded separately can fall under 50% and show as new; the interface shows both rides side by side so the user decides.
- Validate with real data: count false "new" and false "overlap" results over a few months and adjust.
