# AssetTrack 360 REV07

Replaces REV06. Fixes the actual Chromium text fill on the Asset Details toolbar. If REV05 or REV06 is deployed, replace only `app/templates/asset.html` at the same path, commit, and redeploy. Open the affected asset and press Ctrl+F5. No migration is needed.

Chromium verified all six rendered text fills and their backgrounds at 1440px and 390px, in default and hover states.
