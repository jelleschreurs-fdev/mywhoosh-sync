# mywhoosh-sync

Get your MyWhoosh rides into Garmin Connect, and see exactly what happens before it happens.

MyWhoosh has no Garmin Connect integration. Existing scripts upload your latest ride blindly. `mywhoosh-sync` puts your rides next to what's already in Garmin, shows which ones match, and lets you pick what to upload. It keeps a ledger, so nothing gets uploaded twice.

![screenshot](docs/screenshot.png)

## What it does

- **Compare before you upload.** Every ride is shown next to the Garmin activity it matches, with how far the start times differ. Matches are exact (start within 2 min) or overlapping (at least 50% overlap, e.g. a watch started later).
- **No duplicates.** Three checks: the local ledger, a time-overlap check against your Garmin activities right before each upload, and Garmin's own duplicate response.
- **History, not just the last ride.** MyWhoosh overwrites its FIT file after each ride. This tool archives every ride it sees, and reads older rides from an inbox folder (your Strava archive or downloads from mywhoosh.com).
- **Correct averages.** MyWhoosh files often miss average power, heart rate and cadence in the session summary. These are filled in before upload, and temperature is removed (same fix as MyWhoosh2Garmin).
- **Works without Garmin login.** See below.

## Install

Python 3.10+.

```
pipx install git+https://github.com/<you>/mywhoosh-sync
mywhoosh-sync
```

This opens the interface at http://127.0.0.1:8787. It only listens on your own computer.

## Connecting Garmin

Garmin changed its login in March 2026, and [garth](https://github.com/matin/garth), the library almost every Garmin tool uses, is no longer maintained. Logging in may be refused (HTTP 429). Saved tokens usually keep working.

So there are two ways:

| | Log in | Without login (CSV) |
|---|---|---|
| Compare with Garmin | Live | From a CSV export |
| Upload | Automatic | You import the prepared files yourself |
| Reliability | Depends on Garmin | Always works |

**CSV route:** in Garmin Connect on the web, go to Activities and choose *Export CSV*. Load that file in the tool. New rides are cleaned and placed in `~/.mywhoosh-sync/to_upload`. Import them via *Import Data* in Garmin Connect, then mark them as imported, or load a fresh CSV and the tool sees them.

## Getting your history in

1. Strava: *Settings > My Account > Download or delete your account > Request your archive*. You'll get a zip with your original FIT files.
2. Unzip it into `~/.mywhoosh-sync/inbox/`.
3. Fetch rides for the period you want. Activities recorded by a Garmin device are recognised and skipped.

## Command line

```
mywhoosh-sync                               # interface (default)
mywhoosh-sync sync --from 2026-09-01 --dry-run
mywhoosh-sync sync --from 2026-09-01        # shows the plan, asks before uploading
mywhoosh-sync login                         # log in and save the token
mywhoosh-sync status                        # ledger
mywhoosh-sync watch                         # upload automatically after each ride
```

Environment variables: `M2G_HOME` (data folder, default `~/.mywhoosh-sync`), `M2G_MYWHOOSH_DIR` (if MyWhoosh is installed somewhere unusual).

## Where things are

| | |
|---|---|
| `ledger.db` | what happened to each ride |
| `archive/` | raw copy of every MyWhoosh ride |
| `clean/` | cleaned files that were sent to Garmin |
| `inbox/` | older FIT / FIT.gz files you add |
| `to_upload/` | CSV route: files to import yourself |
| `garmin_tokens/` | Garmin login token (keep private) |

## Limits

- Uses Garmin's unofficial API. It can break whenever Garmin changes something.
- The interface is in Dutch for now.
- Tested with generated FIT files and a fake Garmin backend, not yet against every MyWhoosh version.

## Credits

- [MyWhoosh2Garmin](https://github.com/JayQueue/MyWhoosh2Garmin) by JayQueue: MyWhoosh file locations and the FIT clean-up approach.
- [mw2gc](https://github.com/embeddedc/mw2gc) by embeddedc: the original averages fix.
- [garth](https://github.com/matin/garth) by matin, [fit_tool](https://bitbucket.org/stagescycling/python_fit_tool) by Stages Cycling.

## License

GPL-3.0-or-later, because the clean-up logic is derived from MyWhoosh2Garmin (GPL-3.0).

Not affiliated with MyWhoosh, Garmin or Strava.
