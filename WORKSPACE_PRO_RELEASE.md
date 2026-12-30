# AssetTrack 360 | Workspace Pro REV02

Source package for the existing Flask application, not a deployed update. Existing customer database, secrets and device credentials must stay on the hosting service. No new schema migration or environment variable is required by this redesign.

## Changes
- Shared navy/cyan workplace shell, current-page navigation highlighting, improved focus and contrast. The original creator credit, copyright, workspace display name and initials remain intact.
- Fleet Overview: smaller status tiles, asset-type icons, Fleet Tracking and Alarm Centre shortcuts, and last-recorded speed that never converts missing speed to zero.
- Fleet Tracking: tracker selector, map, right-side inspector, honest GPS age, fold-out safety/evidence, and existing Trips and History access. Leaflet 1.9.4 is bundled with its license. OpenStreetMap tiles still depend on network access. An old valid fix can show a last-known pin; no fix produces no pin.
- Public homepage: tighter desktop hero and navigation. Existing promotional visual retained.
- Trips, alarms, engineering and other screens on the common template inherit the shared workspace style. Their page-specific workflows were not rewritten. Special standalone UIs keep their own layouts.

## How to try it
1. Extract the source to a new folder. For Git-based hosting, compare it on a new branch against the deployed commit; do not overwrite current changes blindly.
2. Keep the existing build and start configuration. Install `requirements.txt` in the project virtual environment if needed. For local or staging tests, set `DATABASE_URL` and `SECRET_KEY` in that environment, pointing to a test database, not production.
3. Deploy to a staging service first, then open Fleet Overview and Fleet Tracking. Test an offline tracker, a fresh tracker, and a tracker with no fix; confirm Trips, History, Alarm Centre and device switching on desktop and phone. Check actual map-tile access and compare the scope before merging.
4. Rollback is a revert of the source change; this release does not require a database rollback.

## Validation
Regression suite: 82 passed, 1 skipped. A final Chromium smoke test after the browser-only fix loaded the public homepage, overview, fleet tracking, trips, history, alarms, asset register and asset detail. It checked narrow layouts for overview and fleet (390 CSS px), verified the last-known marker and verified that no GPS means no marker. Included screenshots are REV01 layout previews with isolated synthetic test data and predate the restored name display. REV02 restores only name/credit markup and was checked for template syntax and archive integrity. External tiles, PostgreSQL production, physical trackers, and deployment were not verified. No AI feature was added to this product.
