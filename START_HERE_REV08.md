# AssetTrack 360 REV08: Mobile Workspace

Based on REV07. The complete project is included. The six changed/new application files are listed below. No database migration or tracker firmware update is required. Public pages, creator credit, GPS validation and customer access rules are unchanged.

## Deploy to staging

1. Unzip and work on a new branch in the AssetTrack 360 repository (for example `mobile-workspace-rev08`). If already on REV07, copy only the six application files to their matching paths. Otherwise compare against your current branch before replacing any files.
2. Deploy the branch normally. Do not clear `main`.
3. Sign in on a phone and confirm Overview, Fleet, Livestock and More. Open Fleet, select a known tracker, tap Tracker details, close the sheet, and open Trips. Verify that last-known GPS is not labelled live. Visit the asset's details page and check the pale toolbar links.
4. Repeat on Android Chrome and iPhone Safari before promoting to production; use a real tracker and map tiles on staging.

## Local verification

Chromium at 360, 390 and 430 CSS pixels: dashboard width, 44px minimum bottom controls, More drawer and Escape/focus return, tracker details sheet and Escape/focus return. Fleet navigation opened the tracking page. At 1440px resizing restored the inline inspector. All six asset toolbar text fills checked. Browser fixture uses a local SQLite DB and test data; external map tiles were blocked. No physical device or live deployment was tested.

## Changed application files

- `app/static/fleet_sheet.js`
- `app/static/mobile_workspace.css`
- `app/static/modern_navigation.js`
- `app/static/modern_rev28_full.css`
- `app/templates/_fleet_workspace.html`
- `app/templates/base.html`
