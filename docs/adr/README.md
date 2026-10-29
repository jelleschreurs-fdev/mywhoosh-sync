# Architecture decisions

Short records of decisions that shape this project, so the reason survives longer than the conversation it came from.

Each record has a status and an origin:

- **Status**: Accepted, Superseded (with a link), or Assumption: a working value that still needs real-world validation.
- **Origin**: Owner decision (the maintainer chose it explicitly) or Proposed (suggested during development and adopted; open to challenge).

| # | Decision | Status | Origin |
|---|---|---|---|
| [0001](0001-separate-repos-with-hooks.md) | Keep the sync tool separate; extensions use server hooks | Accepted | Owner decision |
| [0002](0002-read-official-upload-unofficial.md) | Read via the official Personal API, upload via the unofficial login | Accepted | Proposed |
| [0003](0003-upload-as-edge-device.md) | Optionally upload rides as an Edge 1040 | Accepted, with risk | Proposed |
| [0004](0004-matching-and-duplicates.md) | Matching thresholds and three duplicate checks | Thresholds: Assumption | Proposed |
| [0005](0005-local-only-server.md) | Local-only server, no accounts | Accepted | Owner decision |
| [0006](0006-archive-and-ledger.md) | Archive every MyWhoosh file, keep a ledger | Accepted | Proposed |
| [0007](0007-fit-clean-up.md) | Clean FIT files before upload | Accepted | Proposed |

New record: copy the shape of an existing one, take the next number, add it to this table. Do not edit an accepted record to change its meaning; write a new one that supersedes it.
