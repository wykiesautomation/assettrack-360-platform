# AssetTrack 360 REV11 - Asset Setup safety and contrast

Based on REV10 source archive. Apply on a staging branch, not directly to production.

Changed:
- app/routes.py
- app/templates/asset_device_setup.html

Asset & Device Setup now has Delete Asset for selected assets. This is deliberately limited to assets with no devices, GPS locations, readings or alarms. Database foreign keys block any remaining references. Exact asset name + DELETE + browser confirmation are required. For populated assets use the existing protected Admin Test Data Cleanup workflow.

The Connect New Device and Save Asset & Device Link purple buttons now have forced white text in all states.

No database migration. No deletion has been executed. Do not overwrite newer live code without merging. Test with an empty test asset and a protected asset, and test the button contrast after navigation. Production deployment and live database tests not performed.
