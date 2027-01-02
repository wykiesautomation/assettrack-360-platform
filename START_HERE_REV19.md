# AssetTrack 360 REV19 | Asset deletion after Unlink

REV18 checked whether the device was active without checking whether its channel assignment was disabled. The Unlink workflow intentionally leaves the device active and disables assignments. REV19 removes inactive/stale references for the selected asset within the cleanup transaction, and protects an enabled assignment on an active device. The rejection identifies the device UID, channel and signal. A detached device and its unrelated channel assignments are retained.

This is the full REV18 project with the targeted fix. For a deployment already on the supplied REV18 baseline, `app/routes.py` is the only application file to replace. No schema migration or firmware change. Keep your deployment configuration and database. Do not replace configuration or reset the database.

1. Back up PostgreSQL and deploy to staging first.
2. In Asset & Device Setup, select a disposable asset with a previously unlinked tracker. Select Delete Asset & History and confirm. Verify the asset disappears and the device and another asset's history still exist. An asset with an enabled channel on an active device should be blocked and show the channel details.
3. After verifying staging, deploy with your normal process. Select JANE only if its retained history may be permanently removed. Do not choose Delete Device or Delete Site.

The supplied regression tests use Flask and SQLite; no production database was accessed.
