# AssetTrack 360 REV10: public homepage

Use a staging branch. If the repository matches the supplied archive, copy these four application files to matching paths:

- `app/templates/public_home.html`
- `app/static/homepage_photo.css`
- `app/static/at360-fleet-livestock-industry.webp`
- `app/static/at360-fleet-livestock-industry-mobile.webp`

Only the public homepage changes. Keep existing backend, settings and database. Test `/` on a real phone and check Customer Login and Book a Live Demo before merging. No database migration or live deployment. Chromium locally checked the rendered template, image, navigation, contact anchor and page width at 320, 390, 430, 768, 1024, 1120 and 1440 px.
