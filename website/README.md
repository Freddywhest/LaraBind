# LaraBind documentation

This is the Docusaurus source for the [package guide](docs/installation.md).
Readers use the installed PHP package and precompiled release kit. Only site
maintainers need Node.js. From website/ use npm ci, then npm start for a
development preview. Use npm run build and npm run serve for static output.
Run python3 ../tests/site_docs.py after a build. The static site is served
from the root URL. Its reserved .invalid canonical URL must be replaced
with the approved origin before publication.

The site is excluded from Composer archives. Do not publish packages, push
tags or deploy the site until the owner authorizes release.
