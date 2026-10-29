# 0003 Optionally upload rides as an Edge 1040

- Status: Accepted, with risk
- Origin: Proposed, adopted in daily use

## Context

Garmin only calculates training load (and so Training Status) for files from a Garmin device or a recognised partner. MyWhoosh files land in Garmin without training load and do not count.

## Decision

With `M2G_DEVICE` (or the button in the interface) the cleaned file gets Garmin's manufacturer id and the product id of the chosen Edge model (`fitio.DEVICES`) in `file_id` and the main `device_info`. Off by default; an unknown device name blocks all uploads until fixed.

## Consequences

- Rides count in Training Status, Training Load and recovery advice.
- The activity in Garmin claims to come from a device that did not record it. That is a misrepresentation towards Garmin's systems. It may conflict with Garmin's terms and could stop working or be detected. Use it for your own account only.
- The interface always shows which device is used, and the original file stays in the archive.
