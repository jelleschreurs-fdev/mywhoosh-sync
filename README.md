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

Python 3.12+.

```
pipx install git+https://github.com/<you>/mywhoosh-sync
mywhoosh-sync
```

This opens the interface at http://127.0.0.1:8787. It only listens on your own computer.

## Connecting Garmin

Reading and uploading are separate, because only reading has an official route.

| | How | Official |
|---|---|---|
| **Read** what is in Garmin, verify uploads, training load, HRV, sleep, Body Battery | [Garmin Personal API](https://developer.garmin.com/gc-developer-program/personal/personal-faq/) key you create yourself | Yes, read-only |
| **Upload** rides | Your Garmin login via [python-garminconnect](https://github.com/cyberjunky/python-garminconnect) (`import_activity`, not re-shared to Strava) | No, can break |
| Fallback | CSV export from Garmin Connect, files prepared in `to_upload/` for manual import | Yes |

After every upload the tool checks Garmin again: is the ride there, and did Garmin calculate a training load? Rides that land without training load are flagged, because they don't count toward Training Status.

## Body impact

The top of the page shows the selected ride as a blueprint (power, cadence, heart rate, zones), this week's load against the last four weeks, and recovery (HRV, resting HR, sleep, Body Battery). Rides that are missing in Garmin are shown as an estimated addition, based on your own load per minute in Garmin. The notes describe, they don't prescribe; the 0.8–1.3 load ratio band is a common rule of thumb, not a diagnosis.

## Fetching rides from MyWhoosh automatically

Riding on an iPad or Apple TV leaves no file on your computer. `mywhoosh-sync mywhoosh-login` stores your MyWhoosh login (locally, file mode 600) so the tool can list your rides and download the FIT files itself. This uses MyWhoosh's unofficial app API, based on [mywhoosh-to-garmin](https://github.com/marcelorodrigo/mywhoosh-to-garmin).

Because that API can change, the client is built to recover:

- **Endpoints** for login, list and download each have a list of candidates. The last one that worked is tried first. Candidates come from the built-in defaults, your own `~/.mywhoosh-sync/endpoints.json`, and an online manifest (`M2G_ENDPOINTS_URL`, e.g. the raw `endpoints.json` in this repo). When MyWhoosh moves something, updating that one file fixes every installation.
- **Fields** that tend to move (start date, ids, list shape) are tried in order; the first one that gives a valid value is remembered and tried first next time. A date only counts if it is plausible (after 2015, not in the future).
- **When it breaks anyway**, the interface says which step failed (login, list or download), and adding FIT files by hand keeps working.

Put your logins in a `.env` file (see `.env.example`); it is read from the folder you start the tool in, and from `~/.mywhoosh-sync/.env.local`. Real environment variables win.

`mywhoosh-sync schedule` installs a Windows scheduled task, started from that same folder: every hour, at logon and after waking from sleep, catching up missed runs, also on battery.

While the app is open it also checks MyWhoosh quietly every hour. Nothing changes on screen unless a new ride is found; then it appears in the list, marked as just fetched and selected, with a notification (a browser notification too if you allow it and the tab is in the background). Set `M2G_AUTO_UPLOAD=1` to upload those rides automatically as well. `mywhoosh-sync schedule remove` removes it.

`mywhoosh-sync mywhoosh-test` logs in and shows your last rides and which date field it found. `mywhoosh-sync auto` is meant for a scheduled task: it fetches new rides and uploads only rides with no match at all in Garmin.

## Running it always (Docker)

Docker only helps on a machine that is always on: a NAS, a Raspberry Pi or a home server. On a laptop that sleeps, the Windows scheduled task does the same job with less overhead.

```
cp .env.example .env      # fill in MyWhoosh, Garmin and M2G_DEVICE
docker compose up -d --build
```

The container runs the app, checks MyWhoosh every hour (`M2G_EVERY_HOURS`) and uploads new rides that have no match in Garmin. Data, tokens and the ledger live in `./data`. The app is published on `127.0.0.1:8787`, so only the machine itself can open it. To open it from another device on your home network, publish `8787:8787` and add that host name or IP to `M2G_ALLOWED_HOSTS`. Everyone on that network can then reach it, including your Garmin upload, so keep it off networks you don't trust.

First run: open the app once and log in to Garmin there (MFA works in the app). After that the stored token is used.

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

## Bikes and components

Hover over the bike to see what's on it; click a point to zoom in. For every component you get the km since it was fitted (split indoor and outdoor), its age, wear against a limit, and an estimated replacement date based on your last 8 weeks.

- Each ride gets a bike: the one you pick on the ride card, otherwise the bike linked to the activity in Garmin Connect (Gear), otherwise your indoor or outdoor bike.
- Wet outdoor rides (Garmin's activity weather) count heavier for chain, cassette, chainrings and brake pads. Factors are rules of thumb and can be changed under `wet_factors` in `gear.json`.
- Per component you choose where it counts: tyres only outdoors, the trainer's cassette only indoors, chain and crankset both.
- Default limits are rules of thumb (chain 4000 km, tyres 3000–4000 km or 3 years, cassette 12 000 km). Measure your chain anyway.
- *Replace with new* closes the old component and starts a new one today, so history is kept.

Your own photo instead of the drawing: a PNG with transparent background, plus where the axles are, where the wheels touch the ground and how tall a wheel is, all in pixels. The bike may face left or stand at an angle; a straight side view against a plain wall gives the cleanest cut-out.

```
mywhoosh-sync bike-photo "Tijdritfiets" bike.png --rear 412,980 --front 1630,980 --ground 1320 --wheel 670 --anchor crankset=1010,1035
```

Everything lives in `~/.mywhoosh-sync/gear.json` and `bikes/`.
