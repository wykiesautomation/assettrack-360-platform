# AssetTrack 360 Modern Workspace / REV04

Full website source, based on REV03. This is source code for the existing Flask deployment, not a database or a deployed update.

## What changed
- Fleet Brief above the map, backed by real status logic for the selected tracker. Check tracker opens the evidence panel; View position centres the map on a valid fix. Offline and confirmed geofence exceptions are not presented as AI output.
- Authenticated, tenant-scoped read-only JSON refresh on `/asset/<id>/safety-twin?device_id=<id>&format=snapshot`. Refreshes automatically every 15 seconds when visible, and on demand. A successful response timestamp indicates that the data service answered, not that the device is online. Refresh failure retains the last position and identifies it as previously loaded. No schema migration, new environment variable, external AI service or fictitious telemetry is required.
- Light desktop and mobile workspace styles from REV03 remain. Livestock and Asset Monitoring logic, standalone tracker app, public homepage and creator credit are unchanged by this release.

## Publish safely
1. Extract the ZIP to a new folder. The project root is the folder containing `app/`, `requirements.txt` and `render.yaml`.
2. In the confirmed AssetTrack 360 GitHub repository, create a branch such as `fleet-brief-rev04`. If your checkout is directly on REV03, the five source files to copy are listed below; otherwise compare/merge first. Do not upload the ZIP as an application file, run the CLEAR script, or force-push.
3. Deploy the branch to staging with the existing settings. Check a device with fresh GPS, an offline tracker, map tile access, and a real phone screen before merging. No database migration is needed. Roll back by reverting the source commit if necessary.

### Changed source files versus REV03
- `app/routes.py`
- `app/templates/safety_twin.html`
- `app/templates/_fleet_workspace.html`
- `app/static/fleet_live.js`
- `app/static/modern_fleet_live.css`

## Validation
Python and JavaScript syntax, Jinja compilation, and local Chromium smoke test with isolated synthetic fixtures. Tested login and tenant isolation, no-store response, fresh/absent/last-known GPS, action links, failed refresh and recovery, desktop navigation and 390px mobile layout. Production API, physical trackers and external tiles were not tested. No GitHub changes or deploy actions were made. The included screenshot uses fixture data and shows the fallback when map tiles are blocked.
