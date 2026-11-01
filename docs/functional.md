# Functional description

What the tool does for the user and which rules it follows. Values marked *assumption* are working values, see the linked decision.

## Goal

Get MyWhoosh rides into Garmin Connect without duplicates, and show what will happen before it happens.

## Screens

The interface is one page (Dutch).

- **Ride card**: the selected ride with power, cadence, heart rate zones and its load: Garmin's value when known, otherwise an estimate.
- **Load and recovery**: load over 28 days, this week against the 4-week average, and HRV, resting heart rate, sleep and Body Battery (Personal API only).
- **Rides next to Garmin**: every ride in the period next to the matching Garmin activity, grouped per week, side by side or as one list.
- **Upload bar**: the checks that matter before uploading, and the upload button.

## Rules

### Matching ([ADR 0004](adr/0004-matching-and-duplicates.md))

| Situation | State | Uploaded? |
|---|---|---|
| Garmin activity starts within 2 min | already in Garmin | no |
| Overlap of at least 50% of the shorter ride (*assumption*) | probably already in Garmin | no |
| File recorded by a Garmin device | already in Garmin | no |
| No match | new | only when selected |
| Uploaded, not yet found in Garmin | not confirmed | no, can be reset |

### Uploading

- Only selected rides are uploaded. Right before uploading, Garmin is checked again.
- Without an upload login, rides are exported to `to_upload/` for manual import.
- After upload the tool confirms whether Garmin has the ride and whether it has training load. Rides without load are flagged because they do not count toward Training Status ([ADR 0003](adr/0003-upload-as-edge-device.md)).

### Automatic mode

- The app checks MyWhoosh every hour (`M2G_EVERY_HOURS`) and only shows something when there is a new ride.
- `auto` (scheduled task) and `daemon` (Docker) fetch and upload only rides with no match at all in Garmin.
- MyWhoosh allows one session at a time. While you ride on another device, its login answers "already logged in from another device". The tool treats that as *in use*, not as a failure: it never forces a login (that could interrupt your ride), shows a calm note instead of an error, and tries again every 20 minutes until the ride is finished.
- A saved MyWhoosh token is reused until it expires (read from the token itself) or MyWhoosh rejects it, so the tool rarely needs to log in at all.
- When the token has less than 3 days left, the tool renews it right after a successful fetch, when MyWhoosh is usually free. If MyWhoosh is in use at that moment, the old token stays valid and nothing is shown; the next fetch tries again.
- There is no known endpoint to log out another device, and the community API documentation ([mywhoosh-community/mywhoosh-api](https://github.com/mywhoosh-community/mywhoosh-api)) lists none either.

### Load

- This week (7 days) against the average of the last 4 weeks. Band 0.8 to 1.3 is shown as normal: a common sports-science rule of thumb, not a diagnosis.
- Rides missing in Garmin get an estimated load: the median of your own Garmin load per minute on cycling activities (at least 3), times the ride's duration.

## Out of scope

- Uploading to Strava or other platforms.
- Coaching or training plans. The tool describes, it does not prescribe.
