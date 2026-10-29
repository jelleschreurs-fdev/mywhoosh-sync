# 0005 Local-only server, no accounts

- Status: Accepted
- Origin: Owner decision

## Decision

The interface is a small standard-library HTTP server on `127.0.0.1`. No accounts, no cloud. Logins live only in `.env` or the token folder in the data directory, never in the repository. POST requests need the `X-M2G: 1` header and an allowed `Host` (blocks other websites and DNS rebinding). Docker binds inside the container and publishes on `127.0.0.1`; `M2G_ALLOWED_HOSTS` opens it to a home network on purpose.

## Consequences

- Nothing to host, nothing to secure on the internet.
- Anyone who can reach the port can upload to your Garmin account. That is why opening it up is an explicit setting with a warning in the README.
