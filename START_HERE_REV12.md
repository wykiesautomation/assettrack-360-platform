# AssetTrack 360 REV12: Final UX

Based on the supplied assettrack-360-platform 1 archive, not a reset of main. Use a Git staging branch; merge the files below with any newer repository changes. Keep the existing database and environment variables. No schema migration. Do not upload the ZIP as a single file to the deployment repository; extract it first.

## Staging acceptance
1. Open Fleet Overview on desktop and phone. Select a tracker, review the map, Trips and Tracking History. Confirm stale GPS remains Last known and a refresh failure is not shown as live.
2. From Add Asset or Vehicle, choose Android Phone. Switch between existing and new assets. Generate a pairing code for a disposable test vehicle, then pair a real phone on staging to confirm telemetry.
3. Open Asset & Device Setup. Check the selected asset and linked device. Expand Advanced Engineering if needed. Confirm linked device deletion is disabled. For an empty disposable asset only, enter its exact name and DELETE. A populated asset should not be removed.
4. Deploy to production only after staging. If needed, roll back by reverting the release commit. No data reset or firmware update.

## Local test results
Four targeted Flask tests passed (Android pairing-code creation, guarded deletion and Fleet dashboard regression). Chromium verified Dashboard, Connect Device and Asset & Device Setup at 360, 390, 430 and 1440 CSS px: no page-level overflow in those test routes, the primary action contrast, create-new selection and asset/device display. Local SQLite fixture, no production records, external map requests blocked. Real-phone and production verification are not part of these results.

## Changed/new files
- `app/routes.py`
- `app/static/final_ux.css`
- `app/static/fleet_live.js`
- `app/templates/asset_device_setup.html`
- `app/templates/base.html`
- `app/templates/connect_device.html`
- `app/templates/dashboard.html`
- `app/templates/safety_twin.html`
- `tests/test_final_ux_rev12.py`
