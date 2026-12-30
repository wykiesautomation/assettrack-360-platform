# AssetTrack 360 Modern Workspace | REV03

Source package built on Workspace Pro REV02. The supplied light reference guided visual design. No backend Python, database schema, data entitlements or API routes were changed. Not deployed.

## What changed
- Shared customer workspace: light lavender/white palette and violet controls, matching state colors, legible icons, one collapsible desktop navigation rail, keyboard-dismissible mobile drawer, Engineering and Integrations groups, directly accessible Alarm Centre.
- Shared and page-specific template styling: Fleet Overview, Fleet Tracking, Trips, History, Assets, Alarms, Devices, setup, reports and engineering screens. A common visual treatment, not a rewrite of each screen's workflows. Public marketing homepage unchanged; standalone tracker screens are not converted to the customer shell.
- Tracking: last recorded accuracy and battery are identified as historical when appropriate. Safety & Events is collapsed initially when GPS is not live. Configured geofences are labelled on hover. Leaflet is served locally; external basemap tiles still require internet connectivity. There is no fabricated live data or AI output and no new AI/API feature.
- Creator credit and website copyright are unchanged from REV02.

## Verification
All Jinja templates compiled. Chromium smoke-tested on local SQLite with an isolated test fixture: overview, fleet tracking, trips, tracking history, alarm centre, asset register, asset/device setup, devices, integrations, livestock and asset detail. Desktop navigation expansion and Engineering disclosure tested; mobile 390px drawer, Escape and no horizontal page overflow checked for overview and fleet tracking. Offline marker/labels and public creator credit checked. The screenshots use test data and deliberately block external map tiles. No production device, production API, provider tile, or deployment test was run.

## Staging and rollout
Extract this ZIP to a new folder. Compare with your staging checkout on a new branch. If the deployed repository has changed since REV02, merge the specific templates/static changes rather than replacing the entire checkout. Keep existing service settings and database. Open staging on desktop and on a real phone; check the map provider, a fresh tracker and a last-known tracker, Trips, History, alarms, engineering actions and account access before merging. No repository clear or force push is needed. Revert the deployment commit to roll back the visual changes.
