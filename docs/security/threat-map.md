# Threat map: mywhoosh-sync

Last updated: 2026-12-16 · Reason: manifest fix (0.2.12)

```mermaid
flowchart LR
  B[Browser, same machine] -- "127.0.0.1 + X-M2G" --> S[m2g server]
  W[Other website] -. "refused: Host / CSRF" .-> S
  S -- "HTTPS, official" --> GP[Garmin Personal API]
  S -- "HTTPS, unofficial" --> GU[Garmin upload]
  S -- "HTTPS, unofficial" --> M[MyWhoosh]
  MF[Online endpoint manifest] -- HTTPS --> S
  S --> D[(Data dir: FIT, ledger, tokens, logs)]
```

Trust boundaries: browser → server (Host check, CSRF header), server → internet (HTTPS), online manifest → server (remote configuration), server → disk.

Highest-value assets: Garmin and MyWhoosh credentials and tokens, the Garmin account, health data in FIT files.

| # | Threat (STRIDE) | Where | Likelihood | Impact | Mitigation | State |
|---|---|---|---|---|---|---|
| T1 | Tampered manifest redirects the MyWhoosh login to another host (S, I) | `M2G_ENDPOINTS_URL` | low | high | Only `https://*.mywhoosh.com` accepted, no credentials in the URL (0.2.12) | present |
| T2 | Token theft from disk (I) | `garmin_tokens/`, token files | medium | high | Owner-only modes; OS keychain | present / **open** |
| T3 | Someone on the home network uploads or changes settings (S, T) | `M2G_ALLOWED_HOSTS` set | low | high | Localhost by default; README warning | present |
| T4 | Garmin blocks the account because of the unofficial login (D) | Upload | medium [Likely] | medium | Reading via the official API; manual `to_upload/` fallback | present |
| T5 | MyWhoosh changes its API and the fetch breaks (D) | `mywhoosh_cloud.py` | high [Likely] | low | Adaptive endpoints, manifest, local `endpoints.json` | present |
| T6 | Readable health data on disk (I) | `archive/`, `clean/`, `ledger.db` | medium | medium | Encryption | **open** |
| T7 | CSRF or DNS rebinding from another website (S) | POST routes | low | high | Host check, `X-M2G` header | present |
| T8 | Inline script XSS in the standalone page (T) | `static/index.html`, base CSP with `'unsafe-inline'` | low | medium | Strict CSP after moving the script out | **open** |
| T9 | Malicious dependency (T, E) | PyPI | low | high | Pinned versions; `pip-audit` | present / **open** |
| T10 | Duplicate uploads pollute Garmin (T) | Upload | low | low | Ledger, overlap check, Garmin duplicate response | present |
| T11 | Data loss (D) | Data directory | medium | medium | Backup | **open** |
