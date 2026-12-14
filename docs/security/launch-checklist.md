# Launch checklist: mywhoosh-sync

Last updated: 2026-12-14 · Reason: start of the fixed set

"Launch" here means a release (new tag, new package). The tool is not meant to be hosted for others; a hosted version would need a new threat map first.

## Security
- [x] Binds to `127.0.0.1` by default; Docker publishes on `127.0.0.1`
- [x] Host check and `X-M2G` header on POST
- [x] Security headers on every response
- [ ] **[blocking]** Manifest host allowlist `*.mywhoosh.com` (T1)
- [ ] Strict CSP for the standalone page (T8)
- [ ] Tokens in the OS keychain (T2)

## Login
- [x] No credentials in the repo or its history (checked at the first public push)
- [x] Personal API used for reading; unofficial login only for upload
- [x] Password, token or key never logged

## Data and GDPR
- [x] Data stays local; no processors
- [ ] FIT archive and ledger encrypted (T6)
- [ ] "Delete all" in the app
- n/a: privacy notice and cookie banner, as long as nothing is hosted

## Dependencies and audit
- [x] `ruff` and `pytest` green in CI on Linux, Windows, macOS
- [ ] `pip-audit` in the release step
- [ ] CodeRabbit review on the change

## Backup and recovery
- [ ] Encrypted backup of the data directory, restore tested once (T11)

## Monitoring and errors
- [x] Audit log with hash chain; refused attempts logged
- [ ] Short incident procedure: leaked token, broken audit log

## Domain, HTTPS and DNS
- n/a: local only

## Accessibility (WCAG 2.2 AA basics)
- [ ] Standalone page checked with keyboard and screen reader

## Rollback
- [x] Previous version via git tag and package
